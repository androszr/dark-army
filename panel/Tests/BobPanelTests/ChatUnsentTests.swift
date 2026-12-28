import XCTest
@testable import BobPanel

/// The daemon as a held message sees it.
@MainActor
final class HeldTransport: TalkTransport {
    var readings: [TalkMissionReading?] = []
    var opened = 0
    var openResult = ActionResult(ok: true, detail: "tab")
    var typed: [String] = []
    var typeResult = ActionResult(ok: true, detail: "")
    private var read = 0

    private func next() -> TalkMissionReading? {
        guard !readings.isEmpty else { return nil }
        defer { read += 1 }
        return readings[min(read, readings.count - 1)]
    }
    func fetchMission() async -> TalkMissionReading? { next() }
    func missionOpen() async -> ActionResult { XCTFail("only its own button opens a lead"); return openResult }
    func fetchChief() async -> TalkMissionReading? { next() }
    func chiefOpen() async -> ActionResult { opened += 1; return openResult }
    func answerQuestion(_ session: String, questionId: String, index: Int) async -> ActionResult { openResult }
    func terminalInput(session: String, text: String) async -> ActionResult {
        typed.append("\(session): \(text)")
        return typeResult
    }
    func conversationPage(session: String, since: Int, key: String) async -> CommChatPage? { nil }

    static func reading(_ session: String, status: String) -> TalkMissionReading {
        TalkMissionReading(mission: MissionSection(available: true, alive: true, sessionId: session),
                           rowState: "waiting", rowSeen: status == "ready",
                           chiefSession: session, chiefStatus: status)
    }
}

/// No written message is lost (`ChatUnsent`), and one written to a
/// conversation that is not up goes in once when it is (`ChatOpener`).
@MainActor
final class ChatUnsentTests: XCTestCase {
    private var suite = ""
    private var store: ChatUnsent!
    private typealias Record = ChatUnsent.Record

    override func setUp() async throws {
        try await super.setUp()
        suite = "unsent-\(UUID().uuidString)"
        CommDrafts.defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        CommDrafts.reset()
        CommImageRefs.reset()
        store = ChatUnsent()
    }

    override func tearDown() async throws {
        CommDrafts.defaults.removePersistentDomain(forName: suite)
        CommDrafts.defaults = .standard
        CommDrafts.reset()
        CommImageRefs.reset()
        try await super.tearDown()
    }

    private func refused(_ text: String, chat: String = "a", _ detail: String = "no") -> Record {
        let record = Record(text: text)
        store.add(record, chat: chat)
        store.settle(record.id, ActionResult(ok: false, detail: detail))
        return record
    }

    func testARefusedMessageOutlivesTheNextSendAndARelaunch() {
        let words = "Keep  the old wording\n— for one release"
        _ = refused(words)
        let second = Record(text: "and this")
        store.add(second, chat: "a")
        XCTAssertEqual(store.shown("a", hidden: nil).map(\.text), [words],
                       "one on its way is its bubble in the chat")
        store.settle(second.id, ActionResult(ok: true, detail: ""))
        XCTAssertTrue(store.records("b").isEmpty)
        let again = ChatUnsent()
        XCTAssertEqual(again.records("a").map(\.text), [words])
        XCTAssertEqual(again.records("a").first?.reason, "no")
    }

    func testAStopBeforeTheAnswerLosesNothingAndSendsNothing() {
        store.add(Record(text: "on its way"), chat: "a")
        store.add(Record(text: "held", state: .waiting), chat: "a")
        let again = ChatUnsent()
        XCTAssertEqual(again.records("a").map(\.state), [.unsent, .unsent])
        XCTAssertEqual(Set(again.records("a").map(\.reason)), [ChatUnsent.closedReason])
    }

    func testTryAgainPressedTwiceSendsOnce() async throws {
        // It arrives while Dark Army takes a minute to answer: the turn is
        // older than the answer, and still takes its bubble away.
        let slow = try XCTUnwrap(store.claim(refused("slow").id))
        let feed = CommChatFeed()
        let start = Date().timeIntervalSince1970
        var clock = start - 60
        await store.send(slow, again: true, session: "a", feed: feed, now: { clock }) {
            clock = start
            return ActionResult(ok: true, detail: "")
        }
        XCTAssertTrue(store.records("a").isEmpty)
        XCTAssertEqual(feed.pending("a").map(\.text), ["slow"], "sent, until the chat shows it")
        feed.adopt(turns: [.init(seq: 1, kind: "user", ts: start - 58, text: "slow")], session: "a")
        XCTAssertTrue(feed.pending("a").isEmpty)

        let record = refused("again")
        XCTAssertNotNil(store.claim(record.id))
        XCTAssertNil(store.claim(record.id))
        XCTAssertEqual(store.shown("a", hidden: nil).first?.state, .sending)
        store.settle(record.id, ActionResult(ok: false, detail: ""))
        XCTAssertEqual(store.records("a").first?.reason, ChatUnsent.noReason,
                       "no reason is still a refusal")
    }

    func testALateArrivalTakesItAwayAndAnOlderOneDoesNot() throws {
        var marked: [CommChat.Echo] = []
        func mark(_ echo: CommChat.Echo) { marked.append(echo) }
        let record = refused("yes", chat: "a", "The daemon did not answer.")
        XCTAssertEqual(store.records("a").first?.reason, ChatUnsent.mayHaveArrived)
        func turn(_ ts: Double) -> CommChat.Turn { .init(seq: 0, kind: "user", ts: ts, text: "yes") }
        store.landed("a", turns: [turn(record.at - 10)], changed: mark)
        XCTAssertEqual(store.records("a").count, 1)
        store.landed("a", turns: [turn(record.at + 5)], changed: mark)
        XCTAssertTrue(store.records("a").isEmpty)
        _ = refused("yes")
        store.landed("a", turns: [turn(record.at + 60)], changed: mark)
        XCTAssertEqual(store.records("a").count, 1, "a refused one never arrived")
        // One turn answers for one message, today and at the next look, and
        // never for one that is a bubble's; a damaged copy is still it.
        let long = "please look at the whole of the release notes, which I pressed"
        for _ in 0..<2 { _ = refused(long, chat: "b", "The daemon did not answer.") }
        let at = record.at + 5
        let one = CommChat.Turn(seq: 1, kind: "user", ts: at, text: long)
        store.landed("b", turns: [one], taken: [1], changed: mark)
        XCTAssertEqual(store.records("b").count, 2)
        for _ in 0..<2 { store.landed("b", turns: [one], changed: mark) }
        XCTAssertEqual(store.records("b").count, 1)
        // The damaged one is handed to the chat's mark.
        XCTAssertTrue(marked.isEmpty, "whole words are no change")
        let two = CommChat.Turn(seq: 2, kind: "user", ts: at + 1,
                                text: "please look at the whole of the release noteshich I pressed, w")
        store.landed("b", turns: [one, two], changed: mark)
        XCTAssertTrue(store.records("b").isEmpty)
        let change = try XCTUnwrap(CommChat.changed(marked, turns: [one, two]).first)
        XCTAssertEqual(change.arrived, two.text)
        // Its resend refused stands above the field with its own Try again.
        XCTAssertTrue(store.canResend(change, chat: "b", sends: true))
        XCTAssertFalse(store.canResend(change, chat: "b", sends: false))
        let again = refused(CommChat.resendLine(long, limit: CommRules.maxChars), chat: "b")
        XCTAssertFalse(store.canResend(change, chat: "b", sends: true))
        store.remove(again.id)
        XCTAssertTrue(store.canResend(change, chat: "b", sends: true))
    }

    func testEditKeepsEachPicture() {
        let one = CommImageRefs.token(for: "/p/one.png", scope: "a")
        let two = CommImageRefs.token(for: "/p/two.png", scope: "a")
        let typed = "see \(one) and \(two)"
        let paths = CommImageRefs.paths(in: typed, scope: "a")
        let sent = CommImageRefs.expand(typed, scope: "a")
        CommImageRefs.forget("a")
        // Another picture was given since: the numbers have moved on.
        let other = CommImageRefs.token(for: "/p/other.png", scope: "a")
        CommDrafts.set("a", other)
        CommDrafts.append("a", CommImageRefs.attached(sent, paths: paths, scope: "a"))
        XCTAssertEqual(CommDrafts.text("a"), "[image-1]\nsee [image-2] and [image-3]")
        XCTAssertEqual(CommImageRefs.expand(CommDrafts.text("a"), scope: "a"),
                       "/p/other.png\nsee /p/one.png and /p/two.png")
    }

    func testTheOldestRefusedOneGoesAtTheLimit() {
        let held = Record(text: "held", state: .waiting)
        store.add(held, chat: "a")
        for n in 0..<ChatUnsent.mostPerChat { _ = refused("m\(n)") }
        XCTAssertEqual(store.records("a").count, ChatUnsent.mostPerChat)
        XCTAssertEqual(store.records("a").first?.id, held.id)
        XCTAssertFalse(store.records("a").contains { $0.text == "m0" })
        for n in 0..<ChatUnsent.mostChats { _ = refused("x", chat: "c\(n)") }
        XCTAssertEqual(store.chats.count, ChatUnsent.mostChats)
        XCTAssertNotNil(store.find(held.id), "one that waits is never thrown away")
    }

    func testOldAndUnknownShapesAreRead() throws {
        CommDrafts.defaults.set(Data("""
            {"a": [{"text": "kept", "later": {"x": 1}, "state": "paused"}, 7, {"id": "e"}]}
            """.utf8), forKey: ChatUnsent.key)
        XCTAssertEqual(ChatUnsent().records("a").map(\.text), ["kept"])
        CommDrafts.defaults.set(Data("[]".utf8), forKey: ChatUnsent.key)
        XCTAssertTrue(ChatUnsent().chats.isEmpty)
    }

    func testWordsMoveToTheSessionThatAppears() {
        _ = refused("older", chat: ChatUnsent.chief)
        _ = refused("own", chat: "s")
        let picture = CommImageRefs.token(for: "/p/a.png", scope: ChatUnsent.chief)
        CommDrafts.set(ChatUnsent.chief, "look \(picture)")
        CommDrafts.set("s", "typed")
        store.move(from: ChatUnsent.chief, to: "s")
        XCTAssertEqual(store.records("s").map(\.text), ["own", "older"])
        XCTAssertTrue(store.records(ChatUnsent.chief).isEmpty)
        XCTAssertEqual(CommImageRefs.expand(CommDrafts.text("s"), scope: "s"), "typed\nlook /p/a.png")
        XCTAssertEqual(CommDrafts.text(ChatUnsent.chief), "")
    }

    /// Off duty and back, a fresh start, a cleared chat: the words follow the
    /// conversation, not the session, and nothing is sent.
    func testAStandingChatKeepsItsMessagesThroughANewSession() {
        store.stands(ChatUnsent.chief, in: "s1")
        let record = refused("Keep the old wording", chat: "s1")
        CommDrafts.set("s1", "half a thought")
        // Off duty: his page shows them.
        store.stands(ChatUnsent.chief, in: ChatUnsent.chief)
        XCTAssertEqual(store.records(ChatUnsent.chief).map(\.id), [record.id])
        // After a relaunch he is another session.
        let again = ChatUnsent()
        again.stands(ChatUnsent.chief, in: "s2")
        XCTAssertEqual(again.records("s2").map(\.text), ["Keep the old wording"])
        XCTAssertEqual(again.records("s2").first?.state, .unsent)
        XCTAssertEqual(CommDrafts.text("s2"), "half a thought")
        // Cleared: straight from one session to the next.
        again.stands(ChatUnsent.chief, in: "s3")
        XCTAssertEqual(again.records("s3").count, 1)
        XCTAssertTrue(again.records("s2").isEmpty)
        // Another standing chat takes none of it.
        again.stands(ChatUnsent.lead(""), in: "l1")
        XCTAssertTrue(again.records("l1").isEmpty)
    }

    func testAStandingChatHasANameThatOutlivesItsSession() {
        var mission = MissionSection(available: true, alive: true, sessionId: "m")
        mission.tabs = [
            MissionTab(id: "t1", sessionId: "c", alive: true, chief: true),
            MissionTab(id: "t2", sessionId: "k", alive: true, scout: true),
            MissionTab(id: "t3", sessionId: "l", alive: true)]
        XCTAssertEqual(["m", "c", "k", "l", "x", ""].map { ChatUnsent.place(of: $0, in: mission) },
                       ["lead:", "chief", "scout", "lead:t3", nil, nil])
    }

    /// An agent that is gone: its messages are listed in every other chat's
    /// briefcase, those kept by an older build too.
    func testMessagesToAGoneAgentAreListed() {
        let gone = refused("to nobody", chat: "gone")
        _ = refused("to Vex", chat: "vex")
        store.add(Record(text: "on its way"), chat: "gone")
        let listed = store.ofGone(than: "here") { $0 == "vex" ? "Vex" : nil }
        XCTAssertEqual(listed.map(\.id), [gone.id])
        XCTAssertTrue(store.ofGone(than: "gone") { $0 == "vex" ? "Vex" : nil }.isEmpty)
        let rows = MessageFieldDesk.briefcase(canPaste: true, drafts: [], unsent: [
            .init(session: "", text: gone.text, who: "", unsent: gone.id)])
        XCTAssertEqual(rows.suffix(3).map(\.title),
                       ["", "Not sent", "\u{201C}to nobody\u{201D} \u{2014} an agent that is gone"])
    }

    /// Words of a hold whose chat went meanwhile.
    func testSpokenWordsStayAsTheDraftOfTheirChat() {
        func keep(_ now: String, written: String) -> String {
            CommDrafts.set("a", now)
            CommDrafts.keepSpoken("and the tests", before: "typed", written: written, chat: "a")
            return CommDrafts.text("a")
        }
        XCTAssertEqual(keep("typed and the", written: "typed and the"), "typed and the tests")
        XCTAssertEqual(keep("typed", written: "typed"), "typed and the tests")
        XCTAssertEqual(keep("typed more", written: "typed"), "typed more\nand the tests")
        XCTAssertEqual(keep("typed and the more", written: "typed and the"), "typed and the tests more")
        store.move(from: "a", to: "b")
        store.move(from: "b", to: "c")
        XCTAssertEqual(store.whereNow("a"), "c")
        store.move(from: "c", to: "a")
        XCTAssertEqual(store.whereNow("b"), "a")
    }

    // MARK: the message that waits

    private func opener(paused: @escaping (String) -> Bool = { _ in false },
                        tick: @escaping () -> Void = {}) -> ChatOpener {
        ChatOpener(store: store, feed: CommChatFeed(), paused: paused, sleep: { _ in tick() })
    }

    func testAMessageToTheChiefOpensHimOnceAndGoesInOnce() async {
        let transport = HeldTransport()
        transport.readings = [HeldTransport.reading("", status: "off"),
                              HeldTransport.reading("", status: "starting"),
                              HeldTransport.reading("s", status: "ready")]
        let record = Record(text: "wake up", state: .waiting)
        store.add(record, chat: ChatUnsent.chief)
        await opener().run(record.id, chat: ChatUnsent.chief, target: .chief, transport: transport)
        XCTAssertEqual(transport.opened, 1)
        XCTAssertEqual(transport.typed, ["s: wake up"])
        XCTAssertNil(store.find(record.id))
    }

    func testARefusedOpeningAndALongWaitSaySo() async {
        let transport = HeldTransport()
        transport.readings = [HeldTransport.reading("", status: "off")]
        transport.openResult = ActionResult(ok: false, detail: "Agents are paused.")
        let record = Record(text: "wake up", state: .waiting)
        store.add(record, chat: ChatUnsent.chief)
        await opener().run(record.id, chat: ChatUnsent.chief, target: .chief, transport: transport)
        XCTAssertEqual(store.find(record.id)?.record.reason, "Agents are paused.")
        // A lead that is off is never opened from here.
        let lead = Record(text: "hello", state: .waiting)
        store.add(lead, chat: ChatUnsent.lead(""))
        await opener().run(lead.id, chat: ChatUnsent.lead(""), target: .lead(""), transport: transport)
        XCTAssertEqual(transport.opened, 1)
        XCTAssertEqual(store.find(lead.id)?.record.reason, ChatOpener.late(.lead("")))
        XCTAssertEqual(store.find(lead.id)?.record.cause, .starting)
        XCTAssertTrue(transport.typed.isEmpty)
    }

    func testOneTakenAwayDoesNotGo() async {
        let transport = HeldTransport()
        transport.readings = [HeldTransport.reading("s", status: "ready")]
        let record = Record(text: "never mind", state: .waiting)
        store.add(record, chat: ChatUnsent.chief)
        var waits = 0
        await opener(paused: { _ in true }, tick: { [store] in
            waits += 1
            if waits == 3 { store!.remove(record.id) }
        }).run(record.id, chat: ChatUnsent.chief, target: .chief, transport: transport)
        XCTAssertTrue(transport.typed.isEmpty)
    }

    func testASecondMessageJoinsTheOneThatWaits() {
        let transport = HeldTransport()
        let opener = opener()
        func hold(_ text: String) -> Bool {
            opener.hold(text, chat: ChatUnsent.chief, target: .chief, transport: transport)
        }
        XCTAssertTrue(hold("one"))
        XCTAssertTrue(hold("two"))
        XCTAssertEqual(store.records(ChatUnsent.chief).map(\.text), ["one\ntwo"])
        XCTAssertFalse(hold(String(repeating: "x", count: CommRules.maxChars)), "too long together")
        XCTAssertEqual(store.records(ChatUnsent.chief).map(\.text), ["one\ntwo"])
        store.remove(store.records(ChatUnsent.chief)[0].id)
    }
}
