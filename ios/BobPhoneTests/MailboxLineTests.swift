import XCTest
@testable import BobPhone

/// One reader per mailbox, many questions (`MailboxLine.swift`), against the
/// pretend Mac.
@MainActor
final class MailboxLineTests: XCTestCase {
    private var mac: PretendMac!

    override func setUp() async throws {
        mac = PretendMac()
        mac.heard()
    }

    /// Start a request and keep its answer in a box.
    private final class Box { var answer: RelayChannel.Answer? }

    private func ask(_ channel: RelayChannel, _ kind: String,
                     _ body: [String: Any] = [:], timeout: TimeInterval = 45) -> (Box, Task<Void, Never>) {
        let box = Box()
        let task = Task { @MainActor in
            box.answer = await channel.request(kind: kind, body: body, timeout: timeout)
        }
        return (box, task)
    }

    func testACheckInPassesNineWaitingReads() async {
        let channel = mac.channel()
        let reads = (0..<9).map { _ in ask(channel, "log") }
        let check = ask(channel, "state")
        await mac.run(30, until: { check.0.answer != nil && reads.allSatisfy { $0.0.answer != nil } })
        XCTAssertEqual(check.0.answer?.status, 200)
        // The first read is already on its way; the check-in goes next.
        XCTAssertEqual(mac.framesSeen.prefix(2).map(\.kind), ["log", "state"])
    }

    func testOneGetIsOutAtATime() async {
        let channel = mac.channel()
        let asks = (0..<5).map { _ in ask(channel, "log") }
        await mac.run(30, until: { asks.allSatisfy { $0.0.answer != nil } })
        XCTAssertEqual(mac.mostGetsOut, 1)
    }

    func testOneReaderPerMailboxAcrossTwoChannels() async {
        let one = mac.channel(), two = mac.channel()
        let a = ask(one, "log"), b = ask(two, "log")
        await mac.run(30, until: { a.0.answer != nil && b.0.answer != nil })
        XCTAssertEqual(a.0.answer?.status, 200)
        XCTAssertEqual(b.0.answer?.status, 200)
        XCTAssertEqual(mac.mostGetsOut, 1)
        XCTAssertEqual(mac.refusals, 0, "the two channels share one numbering")
    }

    func testAnswersInAnyOrderReachTheirOwnAskers() async {
        mac.reverseAnswers = true
        let channel = mac.channel()
        let state = ask(channel, "state"), log = ask(channel, "log")
        await mac.run(30, until: { state.0.answer != nil && log.0.answer != nil })
        XCTAssertTrue(String(decoding: state.0.answer?.body ?? Data(), as: UTF8.self)
            .contains("state_digest"))
        XCTAssertTrue(String(decoding: log.0.answer?.body ?? Data(), as: UTF8.self)
            .contains("events"))
    }

    func testAGetThatFailsOnceIsRepeated() async {
        mac.cutGets = 1
        let check = ask(mac.channel(), "state")
        let took = await mac.run(20, until: { check.0.answer != nil })
        XCTAssertEqual(check.0.answer?.status, 200)
        XCTAssertNotNil(took)
    }

    func testAnOrphanThatTakesTheFirstAnswerIsAskedAgain() async {
        mac.cutGets = 1
        mac.cutLeavesOrphan = true
        let check = ask(mac.channel(), "state")
        await mac.run(45, until: { check.0.answer != nil })
        XCTAssertEqual(check.0.answer?.status, 200)
    }

    func testThreeFailedGetsEndEveryAsker() async {
        mac.cutGets = 3
        let channel = mac.channel()
        let a = ask(channel, "state"), b = ask(channel, "log")
        await mac.run(30, until: { a.0.answer != nil && b.0.answer != nil })
        XCTAssertEqual(a.0.answer?.failure, RelayChannel.Trouble.noConnection)
        XCTAssertEqual(b.0.answer?.failure, RelayChannel.Trouble.noConnection)
    }

    func testAPressWhoseAnswerIsLostIsPostedOnce() async {
        mac.losePressAnswers = true
        mac.cutGets = 1
        let press = ask(mac.channel(), "action",
                        ["action": "dismiss", "command_token": "t1"], timeout: 20)
        await mac.run(40, until: { press.0.answer != nil })
        XCTAssertEqual(mac.posts, 1)
        XCTAssertEqual(mac.presses["t1"], 1)
        XCTAssertEqual(press.0.answer?.failure, RelayChannel.Trouble.macSilent)
    }

    func testAFailedSecondPostLeavesTheQuestionWaiting() async {
        for status in [429, 500] {
            MailboxLine.resetAll()
            mac = PretendMac()
            mac.heard()
            mac.cutGets = 1
            mac.failStatus = status
            let check = ask(mac.channel(), "state")
            await mac.run(10, until: { self.mac.posts == 1 })
            mac.failPosts = 1
            await mac.run(45, until: { check.0.answer != nil })
            XCTAssertEqual(mac.failPosts, 0, "the second post was tried")
            XCTAssertEqual(check.0.answer?.status, 200, "\(status)")
        }
    }

    func testARefusedCopysFailedResendEndsTheQuestion() async {
        mac.raiseFloor(to: 100)
        let check = ask(mac.channel(), "state")
        await mac.run(10, until: { self.mac.posts == 1 })
        mac.failPosts = 1
        let took = await mac.run(20, until: { check.0.answer != nil })
        XCTAssertEqual(mac.refusals, 1)
        XCTAssertEqual(mac.failPosts, 0, "the re-send was tried")
        XCTAssertNotNil(took, "not left to its limit")
        XCTAssertEqual(check.0.answer?.failure, RelayChannel.Trouble.forStatus(429))
    }

    func testAKilledAppsFirstCheckInIsAskedTwice() async {
        mac.defaults.set(mac.now.timeIntervalSince1970 - 5, forKey: MailboxLine.killMarkKey)
        let channel = mac.channel()
        let first = ask(channel, "state")
        await mac.run(30, until: { first.0.answer != nil })
        await mac.run(10)
        XCTAssertEqual(first.0.answer?.status, 200)
        XCTAssertEqual(mac.posts, 2)
        let second = ask(channel, "state")
        await mac.run(30, until: { second.0.answer != nil })
        XCTAssertEqual(mac.posts, 3, "only the first")
    }

    func testAnAcceptedPressBesideARefusedReadIsPostedOnce() async {
        mac.losePressAnswers = true
        let channel = mac.channel()
        let press = ask(channel, "action", ["action": "dismiss", "command_token": "t4"],
                        timeout: 60)
        await mac.run(20, until: { self.mac.presses["t4"] == 1 })
        mac.raiseFloor(to: 500)
        let read = ask(channel, "log")
        await mac.run(30, until: { read.0.answer != nil })
        await mac.run(10)
        XCTAssertEqual(read.0.answer?.status, 200)
        XCTAssertEqual(mac.refusals, 1)
        XCTAssertEqual(mac.presses["t4"], 1)
        XCTAssertEqual(mac.framesSeen.filter { $0.kind == "action" }.count, 1)
        XCTAssertNil(press.0.answer, "left to its limit and receipt")
    }

    func testAnUnnamedRefusalResendsTheOldestOnce() async {
        // The Mac already holds a higher number than this channel's.
        let first = ask(mac.channel(sendCtr: 100), "log")
        await mac.run(30, until: { first.0.answer != nil })
        MailboxLine.resetAll()
        let stale = mac.channel(sendCtr: 0)
        let check = ask(stale, "state")
        await mac.run(30, until: { check.0.answer != nil })
        XCTAssertEqual(check.0.answer?.status, 200)
        XCTAssertEqual(mac.refusals, 1)
    }

    func testABodyArrivingSlowlyIsNotCutAtTheLimit() async {
        mac.slowBody = 30
        let check = ask(mac.channel(), "state", timeout: 15)
        await mac.run(60, until: { check.0.answer != nil })
        XCTAssertEqual(check.0.answer?.status, 200)
    }

    func testLeavingDropsUnsentReadsAndKeepsAnUnsentPress() async {
        mac.postDelay = 1
        let channel = mac.channel()
        let sent = ask(channel, "log")
        let read = ask(channel, "log")
        let press = ask(channel, "action", ["command_token": "t2"])
        await mac.run(0.5)
        channel.leave()
        await mac.run(40, until: {
            sent.0.answer != nil && read.0.answer != nil && press.0.answer != nil
        })
        XCTAssertEqual(read.0.answer?.failure, RelayChannel.Trouble.cutShort)
        XCTAssertEqual(press.0.answer?.status, 200)
        XCTAssertEqual(mac.presses["t2"], 1)
    }

    func testAnAskerThatLeavesHandsItsGetToTheNext() async {
        let channel = mac.channel()
        let first = ask(channel, "log")
        await mac.run(1)
        first.1.cancel()
        let second = ask(channel, "state")
        await mac.run(30, until: { second.0.answer != nil })
        XCTAssertEqual(first.0.answer?.failure, RelayChannel.Trouble.cutShort)
        XCTAssertEqual(second.0.answer?.status, 200)
        XCTAssertEqual(mac.mostGetsOut, 1)
    }

    func testTheUnpairPathCanStillAskAfterwards() async {
        let channel = mac.channel()
        channel.leave()
        let press = ask(channel, "action", ["command_token": "t3"])
        await mac.run(30, until: { press.0.answer != nil })
        XCTAssertEqual(press.0.answer?.status, 200)
    }
}
