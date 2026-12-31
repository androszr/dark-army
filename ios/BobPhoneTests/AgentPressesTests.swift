import XCTest
@testable import BobPhone

/// One place holds, asks for and sends a verb on an agent, and keeps its
/// refusal (`AgentPresses`). Nothing is paired and nothing is sent.
@MainActor
final class AgentPressesTests: XCTestCase {
    private var sent: [(verb: InboxAgentVerb, session: String, held: Bool)] = []
    private var answer = PhoneActionResult(ok: true, detail: "")
    private let session = UUID().uuidString
    private let other = UUID().uuidString
    private let suite = "agent-presses-tests"

    private func client(_ flags: String = "\"can_hide\":true,\"can_close\":true") throws -> PhoneClient {
        let client = PhoneClient()
        client.snapshot = try frame(flags)
        return client
    }

    private func frame(_ flags: String) throws -> Snapshot {
        let rows = [session, other].map { "{\"session_id\":\"\($0)\",\(flags)}" }
            .joined(separator: ",")
        return try JSONDecoder().decode(Snapshot.self, from: Data(
            "{\"generated_at\":1,\"agents\":{\"running\":[\(rows)]}}".utf8))
    }

    private func presses(away: Bool = false, authorised: Bool = true,
                         asked: (() -> Void)? = nil) -> AgentPresses {
        let defaults = UserDefaults(suiteName: suite)!
        defaults.removePersistentDomain(forName: suite)
        return AgentPresses(
            presses: LookPresses(hold: VerdictHold(seconds: 0.05)),
            authorise: { asked?(); return authorised },
            isAway: { _ in away },
            send: { [unowned self] _, verb, session in
                sent.append((verb, session, false))
                return answer
            },
            sendHeld: { [unowned self] _, verb, session in
                sent.append((verb, session, true))
                return answer
            },
            defaults: defaults)
    }

    private func settle() async {
        try? await Task.sleep(nanoseconds: 150_000_000)
    }

    /// Waits for the send that is due, however slow the machine.
    private func until(_ met: () -> Bool) async {
        for _ in 0..<200 where !met() {
            try? await Task.sleep(nanoseconds: 50_000_000)
        }
    }

    func testUndoSendsNothing() async throws {
        let agent = presses()
        let ask = await agent.press(.hide, session: session, name: "Vex", client: try client())
        XCTAssertNil(ask)
        XCTAssertEqual(agent.presses.current?.words, "Hiding Vex")
        agent.undo()
        await settle()
        XCTAssertTrue(sent.isEmpty)
    }

    func testAfterTheWaitOneRequestWithTheRightFields() async throws {
        let agent = presses()
        let client = try client()
        _ = await agent.press(.hide, session: session, name: "Vex", client: client)
        _ = await agent.press(.hide, session: session, name: "Vex", client: client)
        await settle()
        await until { !self.sent.isEmpty }
        XCTAssertEqual(sent.count, 1)
        XCTAssertEqual(sent.first?.held, true)
        XCTAssertEqual(sent.first?.verb.action, PhoneActions.hideSession)
        XCTAssertEqual(sent.first?.verb.fields(session: session), ["session_id": session])
    }

    func testAnAgentThatChangedMeanwhileDropsThePress() async throws {
        let agent = presses()
        let client = try client()
        _ = await agent.press(.hide, session: session, name: "Vex", client: client)
        client.snapshot = try frame("\"can_hide\":false")
        await settle()
        XCTAssertTrue(sent.isEmpty)
    }

    func testFaceIDDeclinedHoldsNothing() async throws {
        var asked = 0
        let agent = presses(away: true, authorised: false, asked: { asked += 1 })
        _ = await agent.press(.hide, session: session, name: "Vex", client: try client())
        XCTAssertEqual(asked, 1)
        XCTAssertNil(agent.presses.current)
        await settle()
        XCTAssertTrue(sent.isEmpty)
    }

    func testAVerbThatCannotBeTakenBackAsksOnce() async throws {
        let agent = presses()
        let client = try client()
        let question = await agent.press(.close, session: session, name: "Vex", client: client)
        let ask = try XCTUnwrap(question)
        XCTAssertTrue(ask.title.contains("Vex"))
        XCTAssertEqual(ask.detail, InboxAgentVerb.close.warning)
        XCTAssertNil(agent.presses.current)
        XCTAssertTrue(sent.isEmpty)
        ask.perform()
        await settle()
        await until { !self.sent.isEmpty }
        XCTAssertEqual(sent.map(\.verb), [.close])
    }

    func testARefusalStandsOnItsOwnAgentUntilPressedAgainOrPutAway() async throws {
        let agent = presses()
        let client = try client()
        answer = PhoneActionResult(ok: false, detail: "Your Mac said no.")
        await agent.deliver(.close, session: session, client: client)
        XCTAssertEqual(agent.note(for: session, client: client)?.text, "Your Mac said no.")
        XCTAssertNil(agent.note(for: other, client: client))
        client.snapshot = try frame("\"can_close\":true")
        XCTAssertNotNil(agent.note(for: session, client: client))
        answer = PhoneActionResult(ok: true, detail: "")
        await agent.deliver(.close, session: session, client: client)
        XCTAssertNil(agent.note(for: session, client: client))
    }

    private func refuse(_ client: PhoneClient, action: String, session: String) {
        let receipt = client.receipts.open(action: action, scope: session,
                                           fields: ["session_id": session],
                                           effect: .rowGone(sessionId: session),
                                           pairingToken: "test")
        client.receipts.refuse(receipt.id, detail: "Not now.")
    }

    func testALedgerRefusalStaysAwayOncePutAway() throws {
        let agent = presses()
        let client = try client()
        defer { client.receipts.receipts.forEach { client.receipts.remove($0.id) } }
        refuse(client, action: PhoneActions.hideSession, session: session)
        XCTAssertEqual(agent.note(for: session, client: client)?.text, "Not now.")
        agent.putAway(session: session, client: client)
        XCTAssertNil(agent.note(for: session, client: client))
    }

    func testAnAnswersRefusalIsNotShown() throws {
        let agent = presses()
        let client = try client()
        defer { client.receipts.receipts.forEach { client.receipts.remove($0.id) } }
        refuse(client, action: PhoneActions.answerQuestion, session: session)
        XCTAssertNil(agent.note(for: session, client: client))
    }

    func testTheMenusOrderForEveryCombination() throws {
        let flags = ["can_close", "can_hide", "can_low_priority", "can_stop", "can_dismiss",
                     "can_switch_local"]
        // The order the plan's drawing lists them in, written out here.
        let order: [(InboxAgentVerb, String)] = [
            (.hide, "can_hide"), (.lowPriority, "can_low_priority"), (.wrapUp, "can_close"),
            (.switchLocal, "can_switch_local"), (.close, "can_close"), (.stop, "can_stop"),
            (.dismissFinished, "can_dismiss"),
        ]
        for mask in 0..<(1 << flags.count) {
            let on = Set(flags.enumerated().filter { mask & (1 << $0.offset) != 0 }
                .map(\.element))
            let body = flags.map { "\"\($0)\":\(on.contains($0))" }.joined(separator: ",")
            let agent = try XCTUnwrap(try frame(body).agents.running.first)
            for wrapUp in [false, true] {
                let expected = order.filter { on.contains($0.1) && ($0.0 != .wrapUp || wrapUp) }
                    .map(\.0)
                XCTAssertEqual(AgentRowActions.list(for: agent, wrapUpWritable: wrapUp),
                               expected, "\(on) \(wrapUp)")
            }
        }
    }

    // MARK: - a refusal stands

    private func receipt(_ id: String, _ action: String, at: Double,
                         error: String = "") -> Receipt {
        var one = Receipt(id: id, action: action, scope: session, fields: [:],
                          effect: .none, pairingToken: "test")
        one.createdAt = at
        one.lastError = error
        one.state = error.isEmpty ? .done : .stuck
        return one
    }

    private func standing(_ receipts: [Receipt], kept: AgentPresses.Refusal? = nil,
                          away: [String] = []) -> String? {
        AgentPresses.standing(session: session, receipts: receipts, kept: kept,
                              away: away)?.text
    }

    func testARefusalHasNoAgeAndOtherVerbsDoNotClearIt() {
        let old = receipt("a", PhoneActions.hideSession, at: 1, error: "No.")
        XCTAssertEqual(standing([old]), "No.")
        let answer = receipt("b", PhoneActions.answerQuestion, at: 2)
        let other = receipt("c", PhoneActions.lowPriority, at: 3)
        XCTAssertEqual(standing([old, answer, other]), "No.")
        XCTAssertNil(standing([old, receipt("d", PhoneActions.hideSession, at: 4)]))
        XCTAssertNil(standing([old], away: ["a"]))
        XCTAssertNil(standing([receipt("e", PhoneActions.answerQuestion, at: 5, error: "No.")]))
        XCTAssertNil(standing([receipt("f", PhoneActions.boardUpdate, at: 5, error: "No.")]))
    }

    func testAKeptRefusalOutlivesTheLedgersCopy() {
        let kept = AgentPresses.Refusal(id: "a", action: PhoneActions.hideSession,
                                        text: "No.", at: 1)
        XCTAssertEqual(standing([], kept: kept), "No.")
        XCTAssertNil(standing([receipt("z", PhoneActions.hideSession, at: 9)], kept: kept))
    }

    func testALaterPressThatWentEndsTheRefusalForGood() throws {
        let agent = presses()
        let client = try client()
        let failed = receipt("a", PhoneActions.hideSession, at: 1, error: "No.")
        let kept = client.receipts.open(
            action: PhoneActions.hideSession, scope: session, fields: [:], effect: .none,
            pairingToken: "test")
        defer { client.receipts.forget() }
        client.receipts.refuse(kept.id, detail: "Not now.")
        agent.keep(session: session, client: client)
        XCTAssertEqual(agent.note(for: session, client: client)?.text, "Not now.")

        // Another screen's press goes through, then the ledger trims it.
        var went = receipt("b", PhoneActions.hideSession,
                           at: Date().timeIntervalSince1970 + 5)
        agent.retire([failed, went])
        client.receipts.forget()
        XCTAssertNil(agent.note(for: session, client: client))
        XCTAssertNil(AgentPresses.standing(
            session: session, receipts: [failed], kept: nil,
            away: UserDefaults(suiteName: suite)!.stringArray(forKey: AgentPresses.awayKey) ?? []))

        // Another verb's success ends nothing.
        went.action = PhoneActions.lowPriority
        let other = client.receipts.open(
            action: PhoneActions.hideSession, scope: session, fields: [:], effect: .none,
            pairingToken: "test")
        client.receipts.refuse(other.id, detail: "Still no.")
        agent.keep(session: session, client: client)
        agent.retire([went])
        client.receipts.forget()
        XCTAssertEqual(agent.note(for: session, client: client)?.text, "Still no.")
    }

    func testUnpairingLeavesNoRefusalBehind() async throws {
        let client = try client()
        let agent = AgentPresses.shared
        defer { agent.forget() }
        client.receipts.refuse(
            client.receipts.open(action: PhoneActions.hideSession, scope: session, fields: [:],
                                 effect: .none, pairingToken: "test").id,
            detail: "Old Mac's words.")
        agent.keep(session: session, client: client)
        agent.putAway(session: "nobody", client: client)
        agent.keep(session: session, client: client)
        XCTAssertNotNil(UserDefaults.standard.data(forKey: AgentPresses.keptKey))
        UserDefaults.standard.set(["x"], forKey: AgentPresses.awayKey)

        client.forgetPairedState()

        XCTAssertNil(UserDefaults.standard.object(forKey: AgentPresses.keptKey))
        XCTAssertNil(UserDefaults.standard.object(forKey: AgentPresses.awayKey))
        XCTAssertNil(agent.note(for: session, client: client))
    }

    func testAPhonesOwnRefusalSurvivesARelaunchAndAnotherVerb() async throws {
        let agent = presses()
        let client = try client()
        answer = PhoneActionResult(ok: false, detail: "no longer paired")
        await agent.deliver(.close, session: session, client: client)
        answer = PhoneActionResult(ok: true, detail: "")
        await agent.deliver(.stop, session: session, client: client)
        let again = AgentPresses(presses: LookPresses(hold: VerdictHold(seconds: 0.05)),
                                 defaults: UserDefaults(suiteName: suite)!)
        XCTAssertEqual(again.note(for: session, client: client)?.text, "no longer paired")
        again.putAway(session: session, client: client)
        XCTAssertNil(again.note(for: session, client: client))
    }

    func testADeclinedFaceIDSaysSoOnTheRow() async throws {
        for verb in [InboxAgentVerb.hide, .lowPriority, .dismissFinished] {
            let agent = presses(away: true, authorised: false)
            let client = try client()
            _ = await agent.press(verb, session: session, name: "Vex", client: client)
            XCTAssertEqual(agent.note(for: session, client: client)?.text,
                           ReceiptLedger.faceNeededLine)
        }
    }

    func testThePressIdNamesOneVerbOnOneAgent() {
        XCTAssertEqual(AgentPresses.id("s", .hide), "agent:s:hide")
        XCTAssertEqual(AgentPresses.session(ofPressId: "agent:s:hide"), "s")
        XCTAssertNil(AgentPresses.session(ofPressId: "card:s:hide"))
    }
}
