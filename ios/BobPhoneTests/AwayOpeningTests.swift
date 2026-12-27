import XCTest
@testable import BobPhone

/// Whole openings through `PhoneClient`, against the pretend Mac, on the
/// stepped clock: each cold and on return, each with home last and away
/// last. The limits are `AwayRules`'.
@MainActor
final class AwayOpeningTests: XCTestCase {
    private var mac: PretendMac!
    private var client: PhoneClient!
    private var lands = 0

    override func setUp() async throws {
        UserDefaults.standard.set(true, forKey: PhoneClient.lastKnownAwayKey)
    }

    private struct Variant { var cold: Bool; var lastAway: Bool; var name: String }
    private static let variants = [
        Variant(cold: true, lastAway: true, name: "cold, away last"),
        Variant(cold: true, lastAway: false, name: "cold, home last"),
        Variant(cold: false, lastAway: true, name: "return, away last"),
        Variant(cold: false, lastAway: false, name: "return, home last"),
    ]

    private func fresh(line: Bool) -> PhoneClient {
        let client = PhoneClient(world: mac.world)
        if line { client.storedSocketAddress = { PretendMac.socketAddress } }
        lands = 0
        client.onLive = { [unowned self] in lands += 1 }
        return client
    }

    /// Open the app the way `variant` says, then seconds to the first fresh
    /// picture, or nil past `limit`. `arrange` sets the world up just before.
    private func open(_ variant: Variant, line: Bool, limit: TimeInterval,
                      arrange: (PretendMac) -> Void) async -> TimeInterval? {
        mac = PretendMac()
        UserDefaults.standard.set(variant.lastAway, forKey: PhoneClient.lastKnownAwayKey)
        client = fresh(line: line)
        if !variant.cold {
            // Somebody who left: the app ran at home or away, then went back.
            mac.home = variant.lastAway ? .silent : .reachable
            mac.heard()
            client.start(record: mac.record)
            await mac.run(60, until: { [unowned self] in lands > 0 })
            client.suspend()
            await mac.run(120)
            mac.home = .silent
        }
        arrange(mac)
        lands = 0
        if variant.cold { client.start(record: mac.record) } else { client.wake() }
        let took = await mac.run(limit, until: { [unowned self] in lands > 0 })
        return took
    }

    private func assertOpens(within limit: TimeInterval, line: Bool,
                             file: StaticString = #filePath, at: UInt = #line,
                             check: ((PretendMac, Date) -> Void)? = nil,
                             arrange: (PretendMac) -> Void) async {
        for variant in Self.variants {
            var opened = Date()
            let took = await open(variant, line: line, limit: limit) { mac in
                arrange(mac)
                opened = mac.now
            }
            XCTAssertNotNil(took, "\(variant.name): no picture within \(limit) s",
                            file: file, line: at)
            check?(mac, opened)
            XCTAssertNotEqual(client.status, .unpaired, variant.name, file: file, line: at)
            client.stop()
        }
    }

    /// When the phone first posted to the mailbox, from the opening.
    private func firstMailboxAsk(_ mac: PretendMac, after: Date) -> TimeInterval {
        mac.postTimes.first { $0 >= after }.map { $0.timeIntervalSince(after) } ?? 99
    }

    /// The plan's "asked within", with the stepped clock's polling slack.
    private func assertAsked(within limit: TimeInterval) -> (PretendMac, Date) -> Void {
        { mac, opened in
            XCTAssertLessThanOrEqual(self.firstMailboxAsk(mac, after: opened), limit + 0.1)
        }
    }

    func testALiveLineShowsThePictureAtOnce() async {
        await assertOpens(within: AwayRules.pictureLive, line: true) { $0.line = .up }
    }

    func testALiveLineIsNotHeldUpByWhatWaitsInTheMailbox() async {
        await assertOpens(within: AwayRules.pictureLive, line: true) { mac in
            mac.line = .up
            self.crowd(mac)
        }
    }

    private func crowd(_ mac: PretendMac) {
        let other = mac.channel(sendCtr: 0)
        for _ in 0..<9 { Task { @MainActor in _ = await other.request(kind: "log", body: [:]) } }
        Task { @MainActor in
            _ = await other.request(kind: "action", body: ["command_token": "prepare-x"],
                                    timeout: 165)
        }
    }

    func testAQuickMacAnswersThroughTheMailbox() async {
        await assertOpens(within: AwayRules.pictureAwake, line: false) { $0.heard() }
    }

    func testARestingMacAnswersThroughTheMailbox() async {
        await assertOpens(within: AwayRules.pictureResting, line: false) { mac in
            mac.forget()
        }
    }

    func testALiveLineThatNeverOpensFallsBack() async {
        await assertOpens(
            within: AwayRules.pictureAwake + AwayRules.liveFailureCost, line: true,
            check: assertAsked(within: 2.5)) { mac in
                mac.line = .neverOpens
                mac.heard()
            }
    }

    func testALiveLineWithNoMacOnItFallsBack() async {
        await assertOpens(within: AwayRules.pictureAwake + AwayRules.liveFailureCost,
                          line: true, check: assertAsked(within: 2.5)) { mac in
            mac.line = .noMac
            mac.heard()
        }
    }

    func testASilentLiveLineFallsBackBeforeItsOwnDeadline() async {
        await assertOpens(
            within: AwayRules.pictureAwake + AwayRules.liveFailureCost, line: true,
            check: assertAsked(within: 4.5)) { mac in
                mac.line = .silent
                mac.heard()
            }
    }

    private func assertRestingBehind(_ failed: PretendMac.Line, asked: TimeInterval,
                                     file: StaticString = #filePath, at: UInt = #line) async {
        await assertOpens(within: AwayRules.pictureResting + AwayRules.liveFailureCost,
                          line: true, file: file, at: at,
                          check: { mac, opened in
                              self.assertAsked(within: asked)(mac, opened)
                              XCTAssertGreaterThanOrEqual(
                                  mac.now.timeIntervalSince(opened), PretendMac.restingGap,
                                  "the Mac really rested")
                          }) { mac in
            mac.line = failed
            mac.forget()
        }
    }

    func testARestingMacBehindALineThatNeverOpensStillMeetsTheLimit() async {
        await assertRestingBehind(.neverOpens, asked: 2.5)
    }

    func testARestingMacBehindALineWithNoMacStillMeetsTheLimit() async {
        await assertRestingBehind(.noMac, asked: 2.5)
    }

    func testARestingMacBehindASilentLineStillMeetsTheLimit() async {
        await assertRestingBehind(.silent, asked: 4.5)
    }

    func testASlowLiveLineShowsOnePictureAndSendsNothingAgain() async {
        let took = await open(Self.variants[0], line: true, limit: 30) { mac in
            mac.line = .up
            mac.lineDelay = 3
            mac.heard()
        }
        XCTAssertNotNil(took)
        await mac.run(3)
        XCTAssertEqual(lands, 1)
        // The one hedge: the line's copy and the mailbox's, neither again.
        let states = mac.framesSeen.filter { $0.kind == "state" }
        XCTAssertEqual(states.filter { $0.road == "line" }.count, 1)
        XCTAssertLessThanOrEqual(states.filter { $0.road == "box" }.count, 1)
        client.stop()
    }

    func testWithoutInternetThenMobileDataMeetsTheLimit() async {
        mac = PretendMac()
        client = fresh(line: false)
        mac.internet = false
        mac.heard()
        client.start(record: mac.record)
        await mac.run(20)
        mac.internet = true
        mac.changeNetwork(PathState(usable: true, link: .cellular, gateway: ""))
        let took = await mac.run(AwayRules.pictureAwake, until: { [unowned self] in lands > 0 })
        XCTAssertNotNil(took)
        client.stop()
    }

    func testTheNetworkChangingMidAttemptAsksAgainAtOnce() async {
        mac = PretendMac()
        client = fresh(line: false)
        mac.forget()
        client.start(record: mac.record)
        await mac.run(6)
        let changed = mac.now
        let before = mac.posts
        mac.changeNetwork(PathState(usable: true, link: .cellular, gateway: ""))
        await mac.run(10, until: { [unowned self] in mac.posts > before })
        XCTAssertLessThanOrEqual(mac.now.timeIntervalSince(changed),
                                 AwayRules.pathSettle + 3)
        client.stop()
    }

    func testAHeldGetThatFailsOnceMeetsTheLimit() async {
        await assertOpens(within: AwayRules.pictureAwake, line: false) { mac in
            mac.heard()
            mac.cutGets = 1
        }
    }

    /// Unpacking takes real time on a busy Mac; the stepped clock waits for it.
    func testASlowlyUnpackedPictureStillCountsAsAnAnswer() async {
        await assertOpens(within: AwayRules.pictureAwake, line: false) { mac in
            mac.home = .foreign
            mac.slowUnpack = 0.05
            mac.heard()
        }
    }

    func testAForeignPageAtHomeDoesNotHideAwayAccess() async {
        await assertOpens(within: AwayRules.pictureAwake, line: false) { mac in
            mac.home = .foreign
            mac.heard()
        }
    }

    func testReadsLeftWaitingDoNotHoldUpARestart() async {
        mac = PretendMac()
        client = fresh(line: false)
        mac.heard()
        crowd(mac)
        client.start(record: mac.record)
        await mac.run(1)
        client.stop()
        lands = 0
        client.start(record: mac.record)
        let took = await mac.run(AwayRules.pictureAwake, until: { [unowned self] in lands > 0 })
        XCTAssertNotNil(took)
        client.stop()
    }

    func testAKilledAppSendsNoUsedNumber() async {
        mac = PretendMac()
        mac.heard()
        var saved = 0
        let first = fresh(line: false)
        first.onCounters = { _, send, _ in saved = max(saved, send) }
        first.storedCounters = { (saved, 0) }
        first.start(record: mac.record)
        await mac.run(30, until: { [unowned self] in lands > 0 })
        // Killed: no suspend, no stop, nothing flushed.
        first.killForTests()
        MailboxLine.resetAll()
        let second = fresh(line: false)
        second.storedCounters = { (saved, 0) }
        second.start(record: mac.record)
        let took = await mac.run(AwayRules.pictureAwake, until: { [unowned self] in lands > 0 })
        XCTAssertNotNil(took)
        XCTAssertEqual(mac.refusals, 0)
        second.stop()
    }

    func testAMacAsleepThenBackConnectsByItself() async {
        mac = PretendMac()
        client = fresh(line: false)
        mac.asleep = true
        client.start(record: mac.record)
        await mac.run(100)
        mac.asleep = false
        mac.heard()
        let took = await mac.run(AwayRules.checkInLimitCold + 3, until: { [unowned self] in lands > 0 })
        XCTAssertNotNil(took)
        client.stop()
    }

    private struct Leftover {
        var name: String
        var line = false
        var leave: (PretendMac) -> Void
        /// Put the outside world right again, just before the return.
        var back: (PretendMac) -> Void = { _ in }
    }

    /// Success criterion: without restarting the app.
    func testARunningAppIsNeverSlowerThanARestartedOne() async throws {
        let leftovers: [Leftover] = [
            Leftover(name: "old reads and a PREPARE", leave: { self.crowd($0) }),
            Leftover(name: "a silent line", line: true, leave: { $0.line = .silent }),
            Leftover(name: "a line that never opens", line: true,
                     leave: { $0.line = .neverOpens }),
            Leftover(name: "a line with no Mac", line: true, leave: { $0.line = .noMac }),
            Leftover(name: "a slow line", line: true, leave: { $0.lineDelay = 30 }),
            Leftover(name: "a failed get", leave: { $0.cutGets = 2 }),
            Leftover(name: "an orphaned get", leave: {
                $0.cutGets = 1
                $0.cutLeavesOrphan = true
            }),
            Leftover(name: "a foreign page at home", leave: { $0.home = .foreign }),
            Leftover(name: "no internet", leave: { $0.internet = false }, back: {
                $0.internet = true
                $0.changeNetwork(PathState(usable: true, link: .cellular, gateway: ""))
            }),
            Leftover(name: "the Mac asleep", leave: { $0.asleep = true },
                     back: { $0.asleep = false }),
        ]
        for leftover in leftovers {
            func measure(restart: Bool) async -> TimeInterval? {
                mac = PretendMac()
                var saved = 0
                func launch() -> PhoneClient {
                    let client = fresh(line: leftover.line)
                    client.onCounters = { _, send, _ in saved = max(saved, send) }
                    client.storedCounters = { (saved, 0) }
                    return client
                }
                client = launch()
                mac.heard()
                leftover.leave(mac)
                client.start(record: mac.record)
                await mac.run(2)
                client.suspend()
                // Short, so what was asked is still waiting at the return.
                await mac.run(3)
                leftover.back(mac)
                mac.heard()
                lands = 0
                if restart {
                    client.killForTests()
                    // A restart is a new process: nothing in memory.
                    MailboxLine.resetAll()
                    client = launch()
                    client.start(record: mac.record)
                } else {
                    client.wake()
                }
                let took = await mac.run(
                    AwayRules.pictureResting + AwayRules.liveFailureCost,
                    until: { [unowned self] in lands > 0 })
                client.stop()
                return took
            }
            let running = await measure(restart: false)
            let restarted = await measure(restart: true)
            let kept = try XCTUnwrap(running, "\(leftover.name): running app never landed")
            let again = try XCTUnwrap(restarted, "\(leftover.name): restarted app never landed")
            XCTAssertLessThanOrEqual(kept, again + PretendMac.tick, leftover.name)
        }
    }
}

/// Away, the two reads behind the picture say why they failed, and Try again
/// asks once more. The state answers; the `terminal` and `conversation` reads
/// are set by hand on the pretend Mac.
@MainActor
final class AwayReadTroubleTests: XCTestCase {
    private var mac: PretendMac!
    private var client: PhoneClient!
    private var troubles: [String] = []
    private var frames: [TerminalBytesFrame] = []

    private static let terminalPage =
        #"{"available": true, "session": "s", "data": "aGk=", "bytes_read": 2, "painted": true}"#
    private static let chatPage =
        #"{"available": true, "turns": [], "next_seq": 0, "total": 0}"#
    private static let older = PhoneTerminalPane.olderMacSentence

    override func setUp() async throws {
        UserDefaults.standard.set(true, forKey: PhoneClient.lastKnownAwayKey)
        mac = PretendMac()
        mac.heard()
        mac.board = #"{"available": true, "terminal_stream_supported": true, "conversation_supported": true}"#
        troubles = []
        frames = []
        client = PhoneClient(world: mac.world)
        var landed = false
        client.onLive = { landed = true }
        client.start(record: mac.record)
        await mac.run(60, until: { landed })
        XCTAssertTrue(landed)
    }

    override func tearDown() async throws { client.stop() }

    private func watch() {
        client.watchTerminal("s")
        client.onTerminalBytes = { [unowned self] in frames.append($0) }
        client.onTerminalTrouble = { [unowned self] in troubles.append($0) }
    }

    /// Run one read on the stepped clock until it returns.
    private func finish(_ read: @escaping @MainActor () async -> Void) async {
        var done = false
        Task { @MainActor in
            await read()
            done = true
        }
        await mac.run(120, until: { done })
        XCTAssertTrue(done)
    }

    private func failures() -> [(PretendMac.Read, (String) -> Bool)] {
        [(.silent, { !$0.isEmpty }),
         (.answer(status: 500, body: #"{"error": "the Mac said no"}"#), { $0 == "the Mac said no" }),
         (.answer(status: 200, body: "<html>"),
          { $0 == "The Mac sent something this app could not read." })]
    }

    func testAFailedTerminalReadSaysWhyAndTryAgainLands() async {
        watch()
        for (read, expected) in failures() {
            troubles = []
            frames = []
            mac.reads["terminal"] = read
            await finish { [unowned self] in await client.askTerminalAgain("s") }
            // The pane's own loop may hold the one read; its result answers.
            await mac.run(60, until: { [unowned self] in !troubles.isEmpty })
            XCTAssertTrue(troubles.last.map(expected) ?? false, "\(troubles)")
            mac.reads["terminal"] = .answer(status: 200, body: Self.terminalPage)
            frames = []
            await finish { [unowned self] in await client.askTerminalAgain("s") }
            await mac.run(60, until: { [unowned self] in !frames.isEmpty })
            XCTAssertFalse(frames.isEmpty)
        }
    }

    func testAFailedChatReadSaysWhyAndTryAgainLands() async {
        client.watchConversation("s")
        for (read, expected) in failures() {
            mac.reads["conversation"] = read
            await finish { [unowned self] in await client.askConversationAgain("s") }
            let reason = client.conversationMisses["s"]?.reason ?? ""
            XCTAssertTrue(expected(reason), reason)
            mac.reads["conversation"] = .answer(status: 200, body: Self.chatPage)
            await finish { [unowned self] in await client.askConversationAgain("s") }
            XCTAssertNil(client.conversationMisses["s"])
        }
    }

    func testASecondFailureInARowIsMarkedAndAGoodPageClearsIt() async {
        mac.reads["conversation"] = .answer(status: 500, body: #"{"error": "no"}"#)
        client.watchConversation("s")
        await finish { [unowned self] in await client.catchUpConversation("s") }
        await finish { [unowned self] in await client.catchUpConversation("s") }
        XCTAssertEqual(client.conversationMisses["s"]?.again, true)
        // A Try again that fails keeps the line under the last message.
        await finish { [unowned self] in await client.askConversationAgain("s") }
        XCTAssertEqual(client.conversationMisses["s"]?.again, true)
        mac.reads["conversation"] = .answer(status: 200, body: Self.chatPage)
        await finish { [unowned self] in await client.catchUpConversation("s") }
        XCTAssertNil(client.conversationMisses["s"])
    }

    func testACutShortReadSaysNothing() async {
        watch()
        mac.reads["terminal"] = .silent
        let ask = Task { @MainActor [unowned self] in await client.askTerminalAgain("s") }
        await mac.run(1)
        ask.cancel()
        await mac.run(5)
        _ = await ask.value
        XCTAssertTrue(troubles.isEmpty, "\(troubles)")
    }

    func testALatched404IsSaidAgainAndTryAgainAsksOnceMore() async {
        mac.reads["terminal"] = .answer(status: 404, body: "{}")
        watch()
        await finish { [unowned self] in await client.askTerminalAgain("s") }
        XCTAssertEqual(troubles.last, Self.older)
        XCTAssertTrue(client.terminalUnsupported)
        troubles = []
        await finish { [unowned self] in await client.fetchTerminalBytes() }
        XCTAssertEqual(troubles, [Self.older])
        mac.reads["terminal"] = .answer(status: 200, body: Self.terminalPage)
        await finish { [unowned self] in await client.askTerminalAgain("s") }
        XCTAssertFalse(client.terminalUnsupported)
        XCTAssertFalse(frames.isEmpty)
    }

    private func holdOneMessage() throws {
        let page = try JSONDecoder().decode(ConversationPage.self, from: Data("""
        {"available": true, "turns": [{"seq": 0, "kind": "agent", "text": "done", "ts": 1}],
         "next_seq": 1, "total": 1}
        """.utf8))
        client.conversationCache.apply(page, session: "s")
        XCTAssertEqual(client.conversationCache.conversations["s"]?.turns.isEmpty, false)
    }

    private var lineUnderTheMessages: String? {
        CommChatView.staleWords(hasBubbles: true, miss: client.conversationMisses["s"],
                                unreachable: client.status == .unreachable,
                                lastError: client.lastError)
    }

    /// The whole link down: the check-in fails before any chat read is made.
    func testOnlyTheStateReadFailingStillSaysNotUpToDate() async throws {
        client.watchConversation("s")
        try holdOneMessage()
        XCTAssertNil(lineUnderTheMessages)
        mac.reads["state"] = .answer(status: 500, body: #"{"error": "the Mac said no"}"#)
        await mac.run(60, until: { [unowned self] in client.status == .unreachable })
        XCTAssertNil(client.conversationMisses["s"])
        XCTAssertEqual(lineUnderTheMessages, "the Mac said no")
        XCTAssertEqual(CommChatView.staleWords(hasBubbles: true, miss: nil,
                                               unreachable: true, lastError: ""),
                       ReadTrouble.noAnswer)
        XCTAssertNil(CommChatView.staleWords(hasBubbles: false, miss: nil,
                                             unreachable: true, lastError: "x"))
    }

    func testA404ClearsAnOlderFailure() async {
        client.watchConversation("s")
        mac.reads["conversation"] = .answer(status: 500, body: #"{"error": "no"}"#)
        await finish { [unowned self] in await client.catchUpConversation("s") }
        XCTAssertNotNil(client.conversationMisses["s"])
        mac.reads["conversation"] = .answer(status: 404, body: #"{"error": "not watched"}"#)
        await finish { [unowned self] in await client.catchUpConversation("s") }
        XCTAssertNil(client.conversationMisses["s"])
        XCTAssertEqual(client.conversationUnavailable["s"], "not watched")
    }

    func testTheOlderMacLatchClearsAnOlderFailure() async {
        client.watchConversation("s")
        mac.reads["conversation"] = .answer(status: 500, body: #"{"error": "no"}"#)
        await finish { [unowned self] in await client.catchUpConversation("s") }
        mac.board = #"{"available": true}"#
        await mac.run(60, until: { [unowned self] in !client.snapshot.board.conversationSupported })
        mac.reads["conversation"] = .answer(status: 404, body: "{}")
        await finish { [unowned self] in await client.catchUpConversation("s") }
        XCTAssertTrue(client.conversationUnsupported)
        XCTAssertNil(client.conversationMisses["s"])
    }

    func testTryAgainUnderMessagesKeepsTheLineWhileItAsks() async throws {
        client.watchConversation("s")
        try holdOneMessage()
        mac.reads["conversation"] = .answer(status: 500, body: #"{"error": "no"}"#)
        await finish { [unowned self] in await client.catchUpConversation("s") }
        await finish { [unowned self] in await client.catchUpConversation("s") }
        XCTAssertEqual(lineUnderTheMessages, "no")
        mac.reads["conversation"] = .silent
        let ask = Task { @MainActor [unowned self] in await client.askConversationAgain("s") }
        await mac.run(1)
        XCTAssertEqual(lineUnderTheMessages, "no")
        ask.cancel()
        await mac.run(5)
        _ = await ask.value
    }

    /// At home, an unsealed answer could be anybody's: its words are never
    /// drawn.
    func testAnUnsealedHomeAnswerNeverGivesItsOwnWords() async {
        client.stop()
        UserDefaults.standard.set(false, forKey: PhoneClient.lastKnownAwayKey)
        mac = PretendMac()
        mac.home = .reachable
        client = PhoneClient(world: mac.world)
        var landed = false
        client.onLive = { landed = true }
        client.start(record: mac.record)
        await mac.run(60, until: { landed })
        XCTAssertFalse(client.knowsItIsAway)
        client.watchConversation("s")
        for status in [500, 404, 421] {
            mac.homePlain["conversation"] = (status, #"{"detail": "call this number"}"#)
            await finish { [unowned self] in await client.catchUpConversation("s") }
            XCTAssertEqual(client.conversationMisses["s"]?.reason, ReadTrouble.noAnswer)
            XCTAssertNil(client.conversationUnavailable["s"])
        }
    }

    func testTheChatShowsTheReasonInOrder() {
        let miss = ReadMiss(reason: "The relay's storage is unavailable.", again: false)
        func words(reason: String = "", settled: Bool = false, miss: ReadMiss? = nil,
                   unreachable: Bool = false, lastError: String = "",
                   stalled: Bool = false) -> String? {
            CommChatView.failureWords(reason: reason, settled: settled, miss: miss,
                                      unreachable: unreachable, lastError: lastError,
                                      stalled: stalled)
        }
        XCTAssertNil(words())
        XCTAssertEqual(words(reason: "gone", settled: true, miss: miss), "gone")
        XCTAssertNil(words(reason: ChatPageRules.notWrittenYet, settled: true))
        XCTAssertNil(words(settled: true, miss: miss, unreachable: true, stalled: true))
        XCTAssertEqual(words(miss: miss, unreachable: true, lastError: "x"),
                       "The away connection has a fault of its own right now.")
        XCTAssertEqual(words(unreachable: true, lastError: "x", stalled: true), "x")
        XCTAssertEqual(words(unreachable: true), ReadTrouble.noAnswer)
        XCTAssertEqual(words(stalled: true), ReadTrouble.notYet)
    }

    func testTheLineUnderTheLastMessageNeedsTwoMissesAndSomethingToStandUnder() {
        let once = ReadMiss(reason: "no", again: false)
        let twice = ReadMiss(reason: "no", again: true)
        XCTAssertNil(CommChatView.staleWords(hasBubbles: true, miss: once))
        XCTAssertNil(CommChatView.staleWords(hasBubbles: false, miss: twice))
        XCTAssertEqual(CommChatView.staleWords(hasBubbles: true, miss: twice), "no")
    }
}
