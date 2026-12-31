import SwiftUI
import XCTest
@testable import BobPhone

/// A press on the Dashboard or in Needs you: held for Undo, then written
/// down once (`AskPress.swift`). Sample data only; the client is never
/// started and has no channel to the Mac.
@MainActor
final class AskPressTests: XCTestCase {
    private var client: PhoneClient!
    private var asks = 0
    /// Where the not-sent sheet's Discard bar was laid out, newest last.
    private var bars: [CGRect] = []

    override func setUp() async throws {
        client = PhoneClient()
        client.receipts.forget()
        client.standForTests(record: try record())
        RemoteAuth.shared.reset()
        asks = 0
    }

    override func tearDown() async throws {
        client.receipts.forget()
        client = nil
        RemoteAuth.shared.reset()
    }

    private func record() throws -> PairingRecord {
        try JSONDecoder().decode(PairingRecord.self, from: Data(
            #"{"token":"t","host":"127.0.0.1","port":1,"deviceId":"d"}"#.utf8))
    }

    /// Short holds, so a case can wait one out.
    private func press(allow: Bool = true) -> AskPress {
        let hold = VerdictHold(seconds: 0.05)
        return AskPress(verdicts: VerdictHold(seconds: 0.05),
                        answers: VerdictHold(seconds: 0.05),
                        presses: LookPresses(hold: hold),
                        authorize: { [weak self] in
                            self?.asks += 1
                            if allow { RemoteAuth.shared.grantForSession() }
                            return allow
                        })
    }

    private func wait() async {
        try? await Task.sleep(nanoseconds: 300_000_000)
    }

    /// Waits for the screen, however slow the machine.
    private func until(_ met: () -> Bool) async {
        for _ in 0..<200 where !met() {
            try? await Task.sleep(nanoseconds: 50_000_000)
        }
    }

    private func show(questionA: String = "qa", permissions: [String] = []) throws {
        let prompts = permissions.map {
            #"{"request_id":"\#($0)","session_id":"p-\#($0)","tool_name":"Bash","description":"ls"}"#
        }.joined(separator: ",")
        let blocked = permissions.map {
            #"{"session_id":"p-\#($0)","nickname":"Ledger","project":"P"}"#
        }
        let asking = [("a", questionA), ("b", "qb")].map {
            #"{"session_id":"\#($0.0)","nickname":"Ask","project":"P","can_type":true,"question":{"id":"\#($0.1)","text":"Which?","options":["One","Two"]},"questions":[{"id":"\#($0.1)","text":"Which?","options":["One","Two"]}]}"#
        }
        let waiting = (blocked + asking).joined(separator: ",")
        client.snapshot = try JSONDecoder().decode(Snapshot.self, from: Data(
            #"{"agents":{"waiting":[\#(waiting)]},"permissions":[\#(prompts)],"inbox":{"available":true}}"#.utf8))
    }

    private func item(_ session: String) throws -> PhoneInboxItem {
        try XCTUnwrap(client.decisionItems.first { $0.sessionId == session })
    }

    private func question(_ session: String) throws -> AgentQuestion {
        try XCTUnwrap(AskPress.question(session: session, snapshot: client.snapshot))
    }

    private func written(_ action: String) -> [Receipt] {
        client.receipts.receipts.filter { $0.action == action }
    }

    func testTheLeadQuestionIsAnsweredWithOnePress() async throws {
        try show()
        let press = press()
        let lead = try XCTUnwrap(AskRules.lead(client.decisionItems) {
            AskPress.shape($0, snapshot: client.snapshot)
        })
        await press.answer(lead, question: try question(lead.sessionId), index: 0,
                           client: client)
        XCTAssertTrue(written(PhoneActions.answerQuestion).isEmpty, "held, not sent")
        await wait()
        await until { self.written(PhoneActions.answerQuestion).count >= 1 }
        let sent = written(PhoneActions.answerQuestion)
        XCTAssertEqual(sent.count, 1)
        XCTAssertEqual(sent.first?.fields["option_index"], "0")
    }

    func testUndoSendsNothingAndTheAskIsOfferedAgain() async throws {
        try show()
        let press = press()
        let asked = try item("a")
        await press.answer(asked, question: try question("a"), index: 1, client: client)
        press.undo(asked, client: client)
        await wait()
        XCTAssertTrue(client.receipts.receipts.isEmpty)
        XCTAssertEqual(press.state(asked, client: client), .open(note: ""))
    }

    func testThreeAsksAreHeldAtOnce() async throws {
        try show(permissions: ["r1"])
        let press = press()
        await press.answer(try item("a"), question: try question("a"), index: 0, client: client)
        await press.answer(try item("b"), question: try question("b"), index: 1, client: client)
        await press.verdict(try item("p-r1"), behavior: "allow", client: client)
        await wait()
        await until { self.client.receipts.receipts.count >= 3 }
        XCTAssertEqual(client.receipts.receipts.count, 3)
    }

    func testTwoAllowRequestsBothGo() async throws {
        try show(permissions: ["r1", "r2"])
        let press = press()
        await press.verdict(try item("p-r1"), behavior: "allow", client: client)
        await press.verdict(try item("p-r2"), behavior: "allow", client: client)
        press.verdicts.flush()
        XCTAssertEqual(written(PhoneActions.permissionVerdict).count, 2)

        // Answered elsewhere while held: the line lands on the agent's row.
        try show(permissions: ["r3"])
        await press.verdict(try item("p-r3"), behavior: "allow", client: client)
        client.snapshot.permissions = []
        press.verdicts.flush()
        XCTAssertEqual(written(PhoneActions.permissionVerdict).count, 2)
        XCTAssertEqual(press.note(try item("p-r3"), snapshot: client.snapshot),
                       AskRules.answeredAlready)
    }

    /// Two presses under one id within the wait: the later one takes the
    /// earlier one's place, so one record leaves.
    func testTheSameIdHeldTwiceSendsOnlyTheSecond() async throws {
        try show()
        let press = press()
        let id = PressID.answer(session: "a", question: "qa")
        let target = client!
        for option in [0, 1] {
            press.answers.hold(requestId: id, behavior: String(option)) {
                _ = AnswerBox.sendHeld(index: option, question: "qa",
                                       session: "a", client: target)
            }
        }
        await wait()
        await until { self.written(PhoneActions.answerQuestion).count >= 1 }
        XCTAssertEqual(written(PhoneActions.answerQuestion)
            .map { $0.fields["option_index"] }, ["1"])
    }

    func testTwoQuestionsOfOneSessionBothSend() async throws {
        try show()
        let press = press()
        await press.answer(try item("a"), question: try question("a"), index: 0,
                           client: client)
        await wait()
        await until { self.written(PhoneActions.answerQuestion).count >= 1 }
        try show(questionA: "next")
        await press.answer(try item("a"), question: try question("a"), index: 1,
                           client: client)
        await wait()
        await until { self.written(PhoneActions.answerQuestion).count >= 2 }
        XCTAssertEqual(written(PhoneActions.answerQuestion)
            .map { $0.fields["question_id"] }, ["qa", "next"])
    }

    /// No timer makes an answered ask active again: past the 45 second
    /// deadline, a picture asked for before the Mac accepted, still listing
    /// the question, leaves the card without buttons.
    func testAnAcceptedAnswerKeepsItsButtonsAway() async throws {
        try show()
        let press = press()
        let asked = try item("a")
        await press.answer(asked, question: try question("a"), index: 0, client: client)
        press.answers.flush()
        let sent = try XCTUnwrap(written(PhoneActions.answerQuestion).first)
        let now = Date().timeIntervalSince1970
        client.receipts.accept(sent.id, now: now - 60)
        client.receipts.settled(against: client.snapshot, askedAt: now - 90, now: now)
        XCTAssertEqual(press.state(asked, client: client),
                       .sent(words: AskRules.heldAnswer(label: "One"),
                             line: AskRules.sentWaiting))
    }

    func testAChangedQuestionGetsNoAnswer() async throws {
        try show()
        let press = press()
        let asked = try item("a")
        await press.answer(asked, question: try question("a"), index: 0, client: client)
        try show(questionA: "other")
        press.answers.flush()
        XCTAssertTrue(client.receipts.receipts.isEmpty)
    }

    func testAnAnswerSentFromTheSheetDropsTheHeldOne() async throws {
        try show()
        let press = AskPress()
        let asked = try item("a")
        await press.answer(asked, question: try question("a"), index: 0, client: client)
        _ = await AnswerBox.queue(client: client, action: PhoneActions.answerQuestion,
                              fields: ["session_id": "a", "question_id": "qa",
                                       "option_index": "1"],
                              scope: "a")
        press.answers.flush()
        let sent = written(PhoneActions.answerQuestion)
        XCTAssertEqual(sent.map { $0.fields["option_index"] }, ["1"])
    }

    func testLeavingTheForegroundSendsEachOnce() async throws {
        try show(permissions: ["r1"])
        let press = press()
        await press.answer(try item("a"), question: try question("a"), index: 0, client: client)
        await press.verdict(try item("p-r1"), behavior: "deny", client: client)
        press.verdicts.flush()
        press.answers.flush()
        await wait()
        await until { self.client.receipts.receipts.count >= 2 }
        XCTAssertEqual(client.receipts.receipts.count, 2)
    }

    func testARefusalBringsTheButtonsBack() async throws {
        try show()
        let press = press()
        let asked = try item("a")
        await press.answer(asked, question: try question("a"), index: 0, client: client)
        press.answers.flush()
        let sent = try XCTUnwrap(written(PhoneActions.answerQuestion).first)
        client.receipts.refuse(sent.id, detail: "No terminal.", surfaced: false)
        XCTAssertEqual(press.state(asked, client: client), .open(note: "No terminal."))
    }

    func testTwoDismissesShareOneUndoAndUndoSendsNeither() async throws {
        try show()
        let press = press()
        await press.dismiss([try item("a")], client: client)
        await press.dismiss([try item("b")], client: client)
        XCTAssertEqual(press.presses.current?.words, "Hidden: 2 items")
        XCTAssertTrue(press.isHidden(try item("a"), client: client))
        press.undoDismiss()
        await wait()
        XCTAssertTrue(client.receipts.receipts.isEmpty)
        XCTAssertFalse(press.isHidden(try item("a"), client: client))
    }

    /// The page never counts an entry its Dismiss has hidden.
    func testAHiddenEntryIsNotCounted() async throws {
        try show()
        let press = press()
        XCTAssertEqual(press.waitingCount(client), 2)
        await press.dismiss([try item("a"), try item("b")], client: client)
        XCTAssertEqual(press.waitingCount(client), 0)
        press.undoDismiss()
        XCTAssertEqual(press.waitingCount(client), 2)
    }

    func testDismissAllLeavesThePermissionAsk() throws {
        try show(permissions: ["r1"])
        XCTAssertEqual(PhoneInbox.dismissable(client.decisionItems).map(\.sessionId).sorted(),
                       ["a", "b"])
    }

    /// A line about one ask never shows under the agent's next one.
    func testALineStaysWithItsOwnAsk() async throws {
        try show()
        client.standForTests(record: try record(), away: true)
        let press = press(allow: false)
        await press.answer(try item("a"), question: try question("a"), index: 0, client: client)
        XCTAssertEqual(press.state(try item("a"), client: client),
                       .open(note: ReceiptLedger.faceNeededLine))
        try show(questionA: "next")
        XCTAssertEqual(press.state(try item("a"), client: client), .open(note: ""))

        client.standForTests(record: try record())
        await press.answer(try item("a"), question: try question("a"), index: 0, client: client)
        try show(questionA: "newer")
        press.answers.flush()
        XCTAssertEqual(press.state(try item("a"), client: client), .open(note: ""))
    }

    /// A later refusal of a row verb on an ask is said under it; an answer's
    /// own refusal stays on the card.
    func testALaterRefusalOfAnotherVerbShowsUnderAnAsk() async throws {
        try show()
        let press = press()
        let asked = try item("a")
        _ = client.enqueueHeld(action: PhoneActions.stopSession,
                               fields: ["session_id": "a"], scope: "a")
        let stop = try XCTUnwrap(written(PhoneActions.stopSession).first)
        client.receipts.refuse(stop.id, detail: "It is not running.", surfaced: false)
        XCTAssertEqual(press.rowNote(asked, client: client), "It is not running.")

        client.receipts.forget()
        await press.answer(asked, question: try question("a"), index: 0, client: client)
        press.answers.flush()
        let sent = try XCTUnwrap(written(PhoneActions.answerQuestion).first)
        client.receipts.refuse(sent.id, detail: "No terminal.", surfaced: false)
        XCTAssertNil(press.rowNote(asked, client: client))
    }

    func testDiscardKeepsAPressThatHasGone() throws {
        _ = client.enqueueHeld(action: PhoneActions.stopSession,
                               fields: ["session_id": "a"], scope: "a")
        let one = try XCTUnwrap(written(PhoneActions.stopSession).first)
        let asked = one.state
        client.receipts.accept(one.id, now: Date().timeIntervalSince1970)
        XCTAssertNotNil(client.discardUnlessGone(one.id, asked: asked))
        XCTAssertEqual(client.receipts.receipts.count, 1)
        XCTAssertNil(client.discardUnlessGone(one.id, asked: .accepted))
        XCTAssertNotNil(client.discardUnlessGone(one.id, asked: asked))
    }

    /// Discard all takes what has stopped and leaves a press on its way; Undo
    /// puts back exactly that, with the marks the Mac knows the presses by.
    func testDiscardAllTakesStoppedPressesAndUndoBringsThemBack() throws {
        let pairing = try record()
        client.standForTests(record: pairing)
        let ids = ["a", "b", "c"].map { scope in
            client.receipts.enqueue(action: PhoneActions.boardReview, scope: scope,
                                    fields: [:], effect: .none, pairingToken: pairing.token,
                                    authorised: false).id
        }
        client.receipts.refuse(ids[0], detail: "It is not in Done.", surfaced: true)
        client.receipts.gaveUp(ids[1])
        let taken = client.discardStopped()
        XCTAssertEqual(taken.map(\.id), [ids[0], ids[1]])
        XCTAssertEqual(client.receipts.receipts.map(\.id), [ids[2]])
        client.undoDiscard(taken)
        XCTAssertEqual(client.receipts.receipts.map(\.id), ids)
        client.undoDiscard(taken)
        XCTAssertEqual(client.receipts.receipts.count, 3, "never a second copy")
    }

    /// Undo never carries one Mac's press to another.
    func testUndoAfterAnotherPairingBringsNothingBack() throws {
        try stop(["a", "b"])
        let taken = client.discardStopped()
        XCTAssertEqual(taken.count, 2)
        client.standForTests(record: try JSONDecoder().decode(PairingRecord.self, from: Data(
            #"{"token":"other","host":"127.0.0.1","port":1,"deviceId":"d"}"#.utf8)))
        client.undoDiscard(taken)
        XCTAssertTrue(client.receipts.receipts.isEmpty)
    }

    func testDiscardInTheSheetAsksNothing() throws {
        try stop(["a"])
        try onUnsentSheet { window in
            SpokenScreen.wait { self.button("Throw away", in: window) != nil }
            XCTAssertNil(self.button("Discard all", in: window))
            // The row's Discard is spoken with its press, "Throw away …".
            try self.tap("Throw away", in: window)
            XCTAssertTrue(self.client.receipts.receipts.isEmpty)
            XCTAssertNil(window.rootViewController?.presentedViewController)
            SpokenScreen.wait {
                self.says("1 press discarded", in: window)
                    && self.button("Undo", in: window) != nil
            }
            XCTAssertTrue(self.says("1 press discarded", in: window))
            XCTAssertNotNil(self.button("Undo", in: window))
        }
    }

    /// Discard all is in view however long the list is and wherever it is
    /// scrolled to; typed words and a press on its way stay behind it.
    func testDiscardAllStaysInViewAndUndoes() throws {
        try stop((0..<12).map { "c\($0)" })
        let words = try stop(["s"], action: PhoneActions.terminalInput,
                             fields: ["session_id": "s", "text": "hello"])
        let waiting = client.receipts.enqueue(
            action: PhoneActions.boardReview, scope: "w", fields: [:], effect: .none,
            pairingToken: try record().token, authorised: false).id
        for size in [DynamicTypeSize.large, .accessibility5] {
            try onUnsentSheet(size) { window in
                SpokenScreen.wait { self.discardBar != nil }
                let bar = try XCTUnwrap(self.discardBar, "no bar at \(size)")
                XCTAssertTrue(window.bounds.insetBy(dx: -0.5, dy: -0.5).contains(bar), "\(size)")
                let list = try XCTUnwrap(self.scroller(in: window))
                list.setContentOffset(CGPoint(x: 0, y: max(
                    0, list.contentSize.height - list.bounds.height)), animated: false)
                self.settle()
                XCTAssertEqual(self.discardBar, bar, "\(size)")
                SpokenScreen.wait { self.says("Messages you typed stay.", in: window) }
                XCTAssertTrue(self.says("Messages you typed stay.", in: window))
                try self.tap("Discard all", in: window)
                XCTAssertEqual(Set(self.client.receipts.receipts.map(\.id)),
                               Set(words + [waiting]))
                try self.tap("Undo", in: window)
                XCTAssertEqual(self.client.receipts.receipts.count, 14)
            }
        }
    }

    private var discardBar: CGRect? { bars.last }

    @discardableResult
    private func stop(_ scopes: [String], action: String = PhoneActions.boardReview,
                      fields: [String: String] = [:]) throws -> [String] {
        let token = try record().token
        return scopes.map { scope in
            let id = client.receipts.enqueue(action: action, scope: scope, fields: fields,
                                             effect: .none, pairingToken: token,
                                             authorised: false).id
            client.receipts.gaveUp(id)
            return id
        }
    }

    private func settle() {
        RunLoop.current.run(until: Date().addingTimeInterval(0.6))
    }

    /// The not-sent sheet's page in a window of its own.
    private func onUnsentSheet(_ size: DynamicTypeSize = .large,
                               _ check: (UIWindow) throws -> Void) throws {
        let spoken = SpokenScreen.set(true)
        defer { SpokenScreen.set(spoken ?? false) }
        bars = []
        let page = UnsentSheet(client: client, outbox: OutboxStore())
            .environment(\.dynamicTypeSize, size)
            .environment(\.lookProbe) { [weak self] part, frame in
                if part == "discard-bar" { self?.bars.append(frame) }
            }
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: page)
        window.makeKeyAndVisible()
        defer { window.isHidden = true }
        settle()
        try check(window)
    }

    private func button(_ prefix: String, in window: UIWindow) -> NSObject? {
        var found: NSObject?
        BoardStageScreenTests.elements(window) { object in
            if found == nil, object.accessibilityTraits.contains(.button),
               object.accessibilityLabel?.hasPrefix(prefix) == true { found = object }
        }
        return found
    }

    private func tap(_ prefix: String, in window: UIWindow) throws {
        SpokenScreen.wait { button(prefix, in: window) != nil }
        XCTAssertTrue(try XCTUnwrap(button(prefix, in: window), "no button \(prefix)")
            .accessibilityActivate(), prefix)
        settle()
    }

    private func says(_ words: String, in window: UIWindow) -> Bool {
        var found = false
        BoardStageScreenTests.elements(window) { object in
            if object.accessibilityLabel == words { found = true }
        }
        return found
    }

    private func scroller(in view: UIView) -> UIScrollView? {
        if let found = view as? UIScrollView { return found }
        for child in view.subviews {
            if let found = scroller(in: child) { return found }
        }
        return nil
    }

    /// A Start the Mac put in line answers 409 with `queued`: it worked.
    func testAStartPutInLineIsNotARefusal() {
        let parse = { (json: String) in
            PhoneActionResult.parse(data: Data(json.utf8), code: 409)
        }
        XCTAssertTrue(parse(#"{"ok": false, "detail": "Queued", "queued": true}"#).queued)
        XCTAssertFalse(parse(#"{"ok": false, "detail": "Not allowed"}"#).queued)
    }

    /// Needs you takes the edge swipe while it stands and hands it back.
    func testLeavingThePageGivesTheSwipeBackGestureBack() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        let nav = UINavigationController(rootViewController: UIViewController())
        window.rootViewController = nav
        window.makeKeyAndVisible()
        defer { window.isHidden = true }
        await until { nav.interactivePopGestureRecognizer != nil }
        let gesture = try XCTUnwrap(nav.interactivePopGestureRecognizer)
        let system = gesture.delegate
        for _ in 0..<2 {
            let page = UIHostingController(rootView: Color.clear.background(SwipeBackKeeper()))
            nav.pushViewController(page, animated: false)
            await until { gesture.delegate is SwipeBackKeeper.Keeper }
            XCTAssertTrue(gesture.delegate is SwipeBackKeeper.Keeper)
            nav.popViewController(animated: false)
            await until { gesture.delegate === system }
            XCTAssertTrue(gesture.delegate === system)
        }
    }

    // MARK: - Face ID

    func testAwayFaceIDIsAskedAtThePressAndNeverAgain() async throws {
        try show()
        client.standForTests(record: try record(), away: true)
        let press = press()
        await press.answer(try item("a"), question: try question("a"), index: 0, client: client)
        XCTAssertEqual(asks, 1)
        await wait()
        XCTAssertEqual(asks, 1)
        XCTAssertEqual(written(PhoneActions.answerQuestion).first?.authorised, true)
    }

    func testADeclinedSheetHoldsNothing() async throws {
        try show()
        client.standForTests(record: try record(), away: true)
        let press = press(allow: false)
        await press.answer(try item("a"), question: try question("a"), index: 0, client: client)
        press.answers.flush()
        XCTAssertTrue(client.receipts.receipts.isEmpty)
        XCTAssertEqual(press.state(try item("a"), client: client),
                       .open(note: ReceiptLedger.faceNeededLine))
    }

    func testAtHomeNothingAsks() async throws {
        try show()
        let press = press()
        await press.answer(try item("a"), question: try question("a"), index: 0, client: client)
        press.answers.flush()
        XCTAssertEqual(asks, 0)
        XCTAssertEqual(client.receipts.receipts.count, 1)
    }

    func testAHeldPressFlushedAtTheLockKeepsItsPass() async throws {
        try show()
        client.standForTests(record: try record(), away: true)
        let press = press()
        await press.answer(try item("a"), question: try question("a"), index: 0, client: client)
        RemoteAuth.whileLeaving { press.answers.flush() }
        RemoteAuth.shared.reset()
        let sent = written(PhoneActions.answerQuestion)
        XCTAssertEqual(sent.count, 1)
        XCTAssertEqual(sent.first?.authorised, true)
    }

    func testWithoutAPassAHeldPressStopsAndSaysWhy() async throws {
        try show()
        client.standForTests(record: try record(), away: true)
        let press = press()
        await press.answer(try item("a"), question: try question("a"), index: 0, client: client)
        RemoteAuth.shared.reset()
        press.answers.flush()
        let sent = written(PhoneActions.answerQuestion)
        XCTAssertEqual(sent.map(\.state), [.stuck])
        XCTAssertEqual(sent.first?.lastError, ReceiptLedger.faceNeededLine)
    }

    func testAHoldMadeInTheChatIsTheOneNeedsYouShows() async throws {
        try show()
        let press = press()
        let asked = try item("a")
        let question = try question("a")
        await press.answer(session: "a", question: question, index: 0, client: client)
        guard case .held = press.state(asked, client: client) else {
            return XCTFail("Needs you does not show the chat's hold")
        }
        await press.answer(asked, question: question, index: 1, client: client)
        press.answers.flush()
        XCTAssertEqual(written(PhoneActions.answerQuestion).map { $0.fields["option_index"] },
                       ["0"])
    }

    func testAHoldMadeInNeedsYouIsTheOneTheChatShows() async throws {
        try show()
        let press = press()
        let question = try question("a")
        let id = PressID.answer(session: "a", question: question.id)
        await press.answer(try item("a"), question: question, index: 0, client: client)
        XCTAssertEqual(press.answers.behavior(for: id), "0")
        await press.answer(session: "a", question: question, index: 1, client: client)
        press.answers.flush()
        XCTAssertEqual(written(PhoneActions.answerQuestion).map { $0.fields["option_index"] },
                       ["0"])
    }

    func testUndoOnOneScreenThenTheOtherScreensAnswerGoes() async throws {
        try show()
        let press = press()
        let question = try question("a")
        await press.answer(session: "a", question: question, index: 0, client: client)
        press.undo(try item("a"), client: client)
        await press.answer(try item("a"), question: question, index: 1, client: client)
        press.undoAnswer(session: "a", question: question.id)
        await press.answer(session: "a", question: question, index: 1, client: client)
        press.answers.flush()
        XCTAssertEqual(written(PhoneActions.answerQuestion).map { $0.fields["option_index"] },
                       ["1"])
    }

    func testTheChatsQuestionSaysWhyTheMacTurnedItsAnswerDown() async throws {
        try show()
        let press = press()
        let question = try question("a")
        await press.answer(session: "a", question: question, index: 0, client: client)
        press.answers.flush()
        let sent = try XCTUnwrap(written(PhoneActions.answerQuestion).first)
        XCTAssertEqual(press.answerNote(session: "a", question: question.id, client: client), "")
        client.receipts.refuse(sent.id, detail: "the terminal is busy")
        XCTAssertEqual(press.answerNote(session: "a", question: question.id, client: client),
                       "the terminal is busy")
        XCTAssertEqual(press.answerNote(session: "a", question: "another", client: client), "")
    }

    /// The later press wins over a hold made in the chat.
    func testASpokenPickDropsTheChatsHold() async throws {
        try show()
        let press = AskPress(answers: .answers, authorize: { true })
        let question = try question("a")
        await press.answer(session: "a", question: question, index: 0, client: client)
        _ = await AnswerBox.pickByVoice(index: 1, question: question, session: "a",
                                        client: client)
        press.answers.flush()
        XCTAssertEqual(written(PhoneActions.answerQuestion).map { $0.fields["option_index"] },
                       ["1"])
    }

    /// A card parked on a question, `choices` answers on it, asked by
    /// session `s`. `asking` puts a pop-up of that session on the screen's
    /// dismissed list, `prompted` an Allow on its finished row.
    private func park(_ question: String = "Which store?", choices: Int = 3,
                      writable: Bool = true, asking: Bool = false,
                      prompted: Bool = false) throws -> PhoneInboxItem {
        let options = (0..<choices).map {
            #"{"label":"Choice \#($0)","detail":"","answer":"Use \#($0)"}"#
        }.joined(separator: ",")
        let row = #"{"session_id":"s","nickname":"Ask","project":"P","can_type":true\#(asking ? #","question":{"id":"q","text":"Now?","options":["One"]},"questions":[{"id":"q","text":"Now?","options":["One"]}]"# : "")}"#
        let prompt = #"{"request_id":"r","session_id":"s","tool_name":"Bash","description":"ls"}"#
        let fp = InboxFingerprint.value(kind: "question", material: "q")
        let acks = asking ? #"{"key":"s:s","kind":"question","fp":"\#(fp)"}"# : ""
        client.snapshot = try JSONDecoder().decode(Snapshot.self, from: Data(
            #"{"agents":{"\#(prompted ? "finished" : "waiting")":[\#(row)]},"permissions":[\#(prompted ? prompt : "")],"inbox":{"available":true,"acks":[\#(acks)]},"board":{"available":true,"decision_answer_writable":\#(writable),"cards":[{"id":"k","title":"Pick a store","project":"P","column_name":"in_progress","session_id":"s","decision_question":"\#(question)","decision_choices":{"question":"Which?","more":false,"risky":false,"options":[\#(options)]}}]}}"#.utf8))
        return try XCTUnwrap(client.decisionItems.first { $0.wire == .decision })
    }

    func testAParkedChoiceIsAnsweredFromItsRow() async throws {
        let press = press()
        let asked = try park()
        let card = try XCTUnwrap(client.boardCard(id: "k"))
        XCTAssertEqual(AskPress.shape(asked, snapshot: client.snapshot), .pickOne)
        var sent: [Receipt] { written(PhoneActions.boardDecisionAnswer) }

        await press.answerDecision(asked, card: card, option: 0, client: client)
        guard case .held(let words, _) = press.state(asked, client: client) else {
            return XCTFail("the press is not held")
        }
        XCTAssertEqual(words, "You answered: Choice 0")
        press.undo(asked, client: client)
        press.presses.flush()
        XCTAssertTrue(sent.isEmpty, "undone")

        await press.answerDecision(asked, card: card, option: 0, client: client)
        await press.answerDecision(asked, card: card, option: 2, client: client)
        press.presses.flush()
        XCTAssertEqual(sent.map { $0.fields["answer"] }, ["Use 2"])
        XCTAssertEqual(sent.first?.fields["expected_decision_question"], "Which store?")
        XCTAssertEqual(sent.first?.fields["card_id"], "k")
        guard case .sent = press.state(asked, client: client) else {
            return XCTFail("the buttons are back while it goes")
        }
        client.receipts.refuse(try XCTUnwrap(sent.first).id, detail: "It was answered.")
        XCTAssertEqual(press.state(asked, client: client), .open(note: "It was answered."))

        client.receipts.forget()
        await press.answerDecision(asked, card: card, option: 1, client: client)
        _ = try park("Something newer?")
        press.presses.flush()
        XCTAssertTrue(sent.isEmpty, "a changed question sends nothing")
        XCTAssertEqual(press.note(asked, snapshot: client.snapshot),
                       AskRules.answeredAlready)
        _ = try park("A third?")
        XCTAssertNil(press.note(asked, snapshot: client.snapshot), "it was about the second")

        // Refused by the Mac after the question had changed: said once, there.
        client.receipts.forget()
        _ = try park()
        await press.answerDecision(asked, card: try XCTUnwrap(client.boardCard(id: "k")),
                                   option: 0, client: client)
        press.presses.flush()
        _ = try park("Something newer?")
        client.receipts.refuse(try XCTUnwrap(sent.first).id, detail: "It changed.")
        XCTAssertEqual(press.state(asked, client: client), .open(note: "It changed."))
        XCTAssertNotNil(press.rowNote(try park("Something newer?", choices: 0), client: client),
                        "a row finds it by its card")
        press.readNote(asked, client: client)
        XCTAssertEqual(sent.first?.state, .refused, "drawn on the row is read")
        _ = try park("A third?")
        XCTAssertEqual(press.state(asked, client: client), .open(note: ""))
        // After a restart an old refusal is not carried to another question.
        let later = self.press()
        later.clock = { Date().timeIntervalSince1970 + ReceiptLedger.refusedShown + 1 }
        XCTAssertEqual(later.state(asked, client: client), .open(note: ""))
        client.receipts.forget()

        // A row's Stop or Dismiss is scoped to the session, not the card.
        let row = try park(choices: 0)
        _ = client.enqueueHeld(action: PhoneActions.inboxAck,
                               fields: ["key": "s:s", "kind": "question", "fingerprint": "f"],
                               scope: "s")
        client.receipts.refuse(try XCTUnwrap(written(PhoneActions.inboxAck).first).id,
                               detail: "Not now.")
        XCTAssertEqual(press.rowNote(row, client: client), "Not now.")
        client.receipts.forget()

        // Each shape is read against the picture its own park just set.
        func drawn(_ item: PhoneInboxItem) -> AskShape {
            AskPress.shape(item, snapshot: client.snapshot)
        }
        XCTAssertEqual([drawn(try park(choices: 0)), drawn(try park(writable: false)),
                        drawn(try park(asking: true)), drawn(try park(prompted: true))],
                       [.row, .row, .row, .row])
    }

    /// The chat and the agent screen send from a task their hold starts.
    func testATaskStartedByAFlushKeepsThePass() async throws {
        try show(permissions: ["r"])
        client.standForTests(record: try record(), away: true)
        RemoteAuth.shared.grantForSession()
        var task: Task<PhoneActionResult, Never>?
        let target = client!
        RemoteAuth.whileLeaving {
            task = Task { @MainActor in
                await target.enqueue(action: PhoneActions.permissionVerdict,
                                     fields: ["request_id": "r", "behavior": "allow"],
                                     scope: "p-r")
            }
        }
        RemoteAuth.shared.reset()
        _ = await task?.value
        XCTAssertEqual(written(PhoneActions.permissionVerdict).first?.authorised, true)
    }
}
