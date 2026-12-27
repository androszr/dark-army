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

    func testTryAgainPressedTwiceSendsOnce() {
        let record = refused("again")
        XCTAssertNotNil(store.claim(record.id))
        XCTAssertNil(store.claim(record.id))
        XCTAssertEqual(store.shown("a", hidden: nil).first?.state, .sending)
        store.settle(record.id, ActionResult(ok: false, detail: ""))
        XCTAssertEqual(store.records("a").first?.reason, ChatUnsent.noReason,
                       "no reason is still a refusal")
    }

    func testALateArrivalTakesItAwayAndAnOlderOneDoesNot() {
        let record = refused("yes", chat: "a", "The daemon did not answer.")
        XCTAssertEqual(store.records("a").first?.reason, ChatUnsent.mayHaveArrived)
        func turn(_ ts: Double) -> CommChat.Turn { .init(seq: 0, kind: "user", ts: ts, text: "yes") }
        store.landed("a", turns: [turn(record.at - 10)])
        XCTAssertEqual(store.records("a").count, 1)
        store.landed("a", turns: [turn(record.at + 5)])
        XCTAssertTrue(store.records("a").isEmpty)
        _ = refused("yes")
        store.landed("a", turns: [turn(record.at + 60)])
        XCTAssertEqual(store.records("a").count, 1, "a refused one never arrived")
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
