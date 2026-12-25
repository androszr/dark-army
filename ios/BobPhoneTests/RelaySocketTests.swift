import XCTest
@testable import BobPhone

/// The socket lane's two pure rules: the one address this app builds, and
/// the reconnect ladder's shape.
@MainActor
final class RelaySocketTests: XCTestCase {
    private let channel = "0123456789abcdef0123456789abcdef"

    func testBuildsOnlyTheWSSFormWithChannelAndSide() {
        let url = RelaySocket.url(base: "wss://sock.example", channel: channel)
        XCTAssertEqual(url?.absoluteString,
                       "wss://sock.example/ws?ch=\(channel)&side=phone")
        let trailing = RelaySocket.url(base: " wss://sock.example/ \n", channel: channel)
        XCTAssertEqual(trailing?.absoluteString,
                       "wss://sock.example/ws?ch=\(channel)&side=phone")
        let nested = RelaySocket.url(base: "wss://sock.example/relay", channel: channel)
        XCTAssertEqual(nested?.absoluteString,
                       "wss://sock.example/relay/ws?ch=\(channel)&side=phone")
        let already = RelaySocket.url(base: "wss://sock.example/ws", channel: channel)
        XCTAssertEqual(already?.absoluteString,
                       "wss://sock.example/ws?ch=\(channel)&side=phone")
    }

    func testTheUpgradeCarriesTheSignedPassAndNeedsOne() {
        let pass = Data(repeating: 9, count: 32)
        let request = RelaySocket.request(base: "wss://sock.example", channel: channel,
                                          pass: pass,
                                          now: Date(timeIntervalSince1970: 1_765_000_000))
        XCTAssertEqual(request?.url?.absoluteString,
                       "wss://sock.example/ws?ch=\(channel)&side=phone")
        XCTAssertEqual(
            request?.value(forHTTPHeaderField: RelayPass.headerName),
            RelayPass.header(pass: pass, lane: "ws", verb: "GET", channel: channel,
                             target: "phone",
                             now: Date(timeIntervalSince1970: 1_765_000_000)))
        XCTAssertNil(RelaySocket.request(base: "wss://sock.example", channel: channel,
                                         pass: Data()))
        let socket = RelaySocket(base: "wss://sock.example", channel: channel)
        socket.wanted = true
        XCTAssertEqual(socket.state, .off)  // no pass: it does not knock
        socket.wanted = false
    }

    func testRefusesEveryOtherScheme() {
        XCTAssertNil(RelaySocket.url(base: "https://sock.example", channel: channel))
        XCTAssertNil(RelaySocket.url(base: "ws" + "://sock.example", channel: channel))
        XCTAssertNil(RelaySocket.url(base: "sock.example", channel: channel))
        XCTAssertNil(RelaySocket.url(base: "", channel: channel))
        XCTAssertNil(RelaySocket.url(base: "wss://", channel: channel))
    }

    func testTheLadderDoublesAndCapsAtMaxBackoff() {
        XCTAssertEqual(RelaySocket.ladder(steps: 7), [1, 2, 4, 8, 16, 30, 30])
        XCTAssertEqual(RelaySocket.nextBackoff(after: 30), RelaySocket.maxBackoff)
        XCTAssertEqual(RelaySocket.nextBackoff(after: 0), 2)
        XCTAssertEqual(RelaySocket.ladder(steps: 0), [])
        XCTAssertTrue(RelaySocket.ladder(steps: 20).allSatisfy { $0 <= RelaySocket.maxBackoff })
    }

    func testASocketWithABadBaseNeverOpensAndStaysOff() {
        let socket = RelaySocket(base: "https://sock.example", channel: channel)
        var states: [RelaySocket.State] = []
        socket.onState = { states.append($0) }
        socket.wanted = true
        XCTAssertEqual(socket.state, .off)
        XCTAssertFalse(socket.isOpen)
        XCTAssertEqual(states, [])
        socket.wanted = false
        XCTAssertEqual(socket.state, .off)
    }

    /// The relay's `peer:` words are read by the socket and never handed
    /// on: `peer:1` is the Mac arriving, `peer:0` leaving, anything else
    /// with the prefix is neither and is dropped; a fresh line has no peer.
    func testThePeerWordsAreParsedAndNeverHandedOn() {
        XCTAssertEqual(RelaySocket.peerWord("peer:1"), true)
        XCTAssertEqual(RelaySocket.peerWord("peer:0"), false)
        XCTAssertEqual(RelaySocket.peerWord(" peer:1\n"), true)
        XCTAssertNil(RelaySocket.peerWord("peer:2"))
        XCTAssertNil(RelaySocket.peerWord("peer:"))
        XCTAssertNil(RelaySocket.peerWord(""))
        XCTAssertNil(RelaySocket.peerWord("eyJhIjoxfQ=="))
        let socket = RelaySocket(base: "wss://sock.example", channel: channel)
        XCTAssertFalse(socket.peerPresent)
        XCTAssertFalse(socket.isOpen)
    }

    func testTheStateWordsAreTheProfilesWords() {
        XCTAssertEqual(RelaySocket.State.off.word, "")
        XCTAssertEqual(RelaySocket.State.connecting.word, "connecting")
        XCTAssertEqual(RelaySocket.State.open.word, "open")
    }

    // MARK: - Limits, against the pretend clock

    private func line(_ mac: PretendMac) -> RelaySocket {
        RelaySocket(base: "wss://sock.example", channel: channel,
                    pass: Data(repeating: 9, count: 32), world: mac.world)
    }

    func testALineNotOpenWithinTheLimitIsAFailedOne() async {
        let mac = PretendMac()
        mac.line = .neverOpens
        let socket = line(mac)
        socket.wanted = true
        await mac.run(RelaySocket.openLimit - 0.5)
        XCTAssertEqual(mac.linesMade, 1)
        await mac.run(RelaySocket.firstBackoff + 1)
        XCTAssertEqual(mac.linesMade, 2, "given up at the limit and opened again")
        XCTAssertNotEqual(socket.state, .open)
        socket.wanted = false
    }

    func testOneMissedPongMovesTheQuestionsAndKeepsTheLine() async {
        let mac = PretendMac()
        let socket = line(mac)
        socket.wanted = true
        await mac.run(1)
        XCTAssertEqual(socket.state, .open)
        mac.line = .silent
        var silent: Date?
        socket.onSilent = { silent = mac.now }
        let asked = mac.now
        socket.probe()
        await mac.run(RelaySocket.pongLimit + 0.5)
        XCTAssertEqual(silent.map { $0.timeIntervalSince(asked) } ?? 0,
                       RelaySocket.pongLimit, accuracy: 0.1)
        XCTAssertEqual(socket.state, .open)
        await mac.run(RelayChannel.socketDeadline, until: { socket.state != .open })
        XCTAssertNotEqual(socket.state, .open, "ten silent seconds close it")
        socket.wanted = false
    }

    func testLaterQuestionsDoNotPushThePongLimitBack() async {
        let mac = PretendMac()
        let socket = line(mac)
        socket.wanted = true
        await mac.run(1)
        mac.line = .silent
        var silent: Date?
        socket.onSilent = { if silent == nil { silent = mac.now } }
        let asked = mac.now
        for _ in 0..<4 {
            socket.probe()
            await mac.run(2)
        }
        XCTAssertEqual(silent.map { $0.timeIntervalSince(asked) } ?? 0,
                       RelaySocket.pongLimit, accuracy: 0.1)
        socket.wanted = false
    }

    func testAQuestionAskedAfterTheLimitFiredGetsTheWholeLimit() async {
        let mac = PretendMac()
        let socket = line(mac)
        socket.wanted = true
        await mac.run(1)
        mac.line = .silent
        var silent: [Date] = []
        socket.onSilent = { silent.append(mac.now) }
        socket.probe()
        await mac.run(RelaySocket.pongLimit + 0.5)
        XCTAssertEqual(silent.count, 1)
        let asked = mac.now
        socket.probe()
        await mac.run(RelaySocket.pongLimit - 1)
        XCTAssertEqual(silent.count, 1, "not moved at once")
        socket.wanted = false
    }

    func testANetworkChangeStartsAFreshLineAtOnce() async {
        let mac = PretendMac()
        mac.line = .neverOpens
        let socket = line(mac)
        socket.wanted = true
        await mac.run(30)
        mac.line = .up
        socket.networkChanged()
        let took = await mac.run(1, until: { socket.state == .open })
        XCTAssertNotNil(took, "the ladder is forgotten")
        socket.wanted = false
    }
}
