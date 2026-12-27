import XCTest
import UserNotifications
@testable import BobPhone

final class NotificationRoutingTests: XCTestCase {
    @MainActor
    func testProductionRouterRestoresAfterUnlockAndRejectsLockedResponse() throws {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: url) }
        let router = PhoneRouter(storageURL: url)
        router.pair(token: "a")
        router.tap(receipt: "00000000-0000-4000-8000-000000000001")
        let pending = router.pendingReceipt!
        router.lock()
        XCTAssertFalse(router.accepts(pending))
        XCTAssertEqual(router.pendingReceipt, pending)
        let restored = PhoneRouter(storageURL: url)
        let before = restored.signal
        restored.pair(token: "a")
        XCTAssertGreaterThan(restored.signal, before)
        XCTAssertEqual(restored.pendingReceipt, pending)
        XCTAssertTrue(restored.accepts(pending))
        restored.go(.board)
        XCTAssertFalse(restored.accepts(pending))
        XCTAssertNil(restored.pendingReceipt)
    }
    @MainActor
    func testProductionRouterRetriesProtectedReadAndScopesNewTapToNewPairing() throws {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: url) }
        let original = PhoneRouter(storageURL: url)
        original.pair(token: "a")
        original.tap(receipt: "00000000-0000-4000-8000-000000000001")
        var protected = true
        let fresh = PhoneRouter(storageURL: url, reader: { url in
            if protected { throw CocoaError(.fileReadNoPermission) }
            return try Data(contentsOf: url)
        })
        fresh.tap(receipt: "00000000-0000-4000-8000-000000000002")
        protected = false
        fresh.pair(token: "b")
        XCTAssertEqual(fresh.pendingReceipt?.receiptId, "00000000-0000-4000-8000-000000000002")
        XCTAssertTrue(fresh.accepts(fresh.pendingReceipt!))
        fresh.forget()
        XCTAssertNil(fresh.pendingReceipt)
        XCTAssertFalse(FileManager.default.fileExists(atPath: url.path))
    }
    func testColdRestoreAndCancelUnlockRetainDestination() throws {
        var state = DestinationState()
        state.pair("pair-a")
        state.tap("receipt-a")
        let restored = try JSONDecoder().decode(DestinationState.self, from: JSONEncoder().encode(state))
        XCTAssertEqual(restored.pending, state.pending)
        XCTAssertTrue(restored.accepts(state.pending!))
    }
    func testReplacementAndDuplicateTapRejectLateResponse() {
        var state = DestinationState()
        state.pair("pair-a"); state.tap("one")
        let old = state.pending!
        state.tap("two")
        XCTAssertFalse(state.accepts(old))
        let second = state.pending!
        state.tap("two")
        XCTAssertFalse(state.accepts(second))
        state.consume(old)
        XCTAssertEqual(state.pending?.receiptId, "two")
    }
    func testPairingSwitchClearsReceipt() {
        var state = DestinationState()
        state.pair("a"); state.tap("one")
        let old = state.pending!
        state.pair("b")
        XCTAssertNil(state.pending)
        XCTAssertFalse(state.accepts(old))
    }
    func testConsumeRequiresExactPresentedRoute() {
        var state = DestinationState()
        state.tap("one"); state.pair("a")
        let current = state.pending!
        XCTAssertTrue(state.accepts(current))
        state.consume(current)
        XCTAssertNil(state.pending)
    }

    // MARK: the Lock Screen card and the banner's Open review button

    func testReviewLinkAndTheCardsChoiceOfLink() {
        XCTAssertEqual(FleetLinks.review("r-1")?.absoluteString, "bobphone://review?run=r-1&from=widget")
        XCTAssertNil(FleetLinks.review(""))
        XCTAssertEqual(FleetLinks.waiter(kind: "picks", runId: "r-1", sessionId: "s-1"),
                       FleetLinks.review("r-1", from: .liveActivity))
        XCTAssertEqual(FleetLinks.waiter(kind: "question", runId: "r-1", sessionId: "s-1"),
                       FleetLinks.agent("s-1", from: .liveActivity))
        XCTAssertEqual(FleetLinks.waiter(kind: "picks", runId: "", sessionId: "s-1"),
                       FleetLinks.agent("s-1", from: .liveActivity))
    }

    @MainActor
    func testARetiredSectionsLinkLandsOnTheTabThatHoldsIt() throws {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: url) }
        let router = PhoneRouter(storageURL: url)
        router.open(try XCTUnwrap(URL(string: "bobphone://review?run=r-1")))
        XCTAssertEqual(router.take(), .dashboard)
        XCTAssertNil(router.takeSection())
        router.open(try XCTUnwrap(URL(string: "bobphone://worktrees")))
        XCTAssertEqual(router.take(), .board)
        XCTAssertNil(router.takeSection())
        XCTAssertNil(MenuSection(rawValue: "review"))
        XCTAssertNil(MenuSection(rawValue: "worktrees"))
    }

    @MainActor
    func testALaterDestinationRetiresAnEarlierLinksSection() throws {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: url) }
        let router = PhoneRouter(storageURL: url)
        let link = try XCTUnwrap(URL(string: "bobphone://map"))
        router.open(link)
        XCTAssertEqual(router.takeSection(), .map)
        router.open(link)
        router.go(.board)
        XCTAssertNil(router.takeSection())
        router.open(link)
        router.openComposer()
        XCTAssertNil(router.takeSection())
    }

    /// Every old word through the real router, then the landing table the
    /// root applies.
    @MainActor
    func testEveryOldLinkLandsOnItsPage() throws {
        let file = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString + ".json")
        defer { try? FileManager.default.removeItem(at: file) }
        let router = PhoneRouter(storageURL: file)
        let sections = Set(MenuSection.allCases.map(\.rawValue))
        let landings: [(String, PhoneLanding.Spot)] = [
            ("fleet", .init(tab: "fleet")),
            ("needs", .init(tab: "dashboard")),
            ("usage", .init(tab: "dashboard")),
            ("scouting", .init(menu: true, section: "plans")),
            ("comm", .init(tab: "fleet", agents: "comm")),
            ("terminals", .init(tab: "fleet", agents: "terminals")),
            ("board", .init(tab: "board")),
        ]
        for (link, want) in landings {
            router.open(try XCTUnwrap(URL(string: "bobphone://" + link)))
            let tab = try XCTUnwrap(router.take(), link)
            let word = router.takeWord()
                ?? router.takeSection()?.rawValue ?? tab.rawValue
            XCTAssertEqual(PhoneLanding.link(word, sections: sections), want, link)
            // The usage sheet rides the router's own slot.
            XCTAssertEqual(router.takeUsage(for: tab), link == "usage", link)
        }
    }

    @MainActor
    func testTheQueueLinkOpensHisTabOnTheQueueSide() {
        XCTAssertEqual(FleetLinks.chiefQueueURL.absoluteString,
                       "bobphone://chief?pane=queue&from=live_activity")
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: url) }
        let router = PhoneRouter(storageURL: url)
        let before = router.queueSignal
        router.open(FleetLinks.chiefQueueURL)
        XCTAssertEqual(router.take(), .chief)
        XCTAssertEqual(router.queueSignal, before + 1)
        // Kept until his tab reads it, once: the tab left on Chat is moved.
        XCTAssertTrue(router.takeQueue())
        XCTAssertFalse(router.takeQueue())
        router.open(FleetLinks.chiefTalkURL)
        XCTAssertFalse(router.takeQueue())
    }

    func testOpenReviewButtonIsPureAndStrict() {
        XCTAssertEqual(LockScreenActions.opens(actionIdentifier: "bob.review.open",
                                               userInfo: ["act": "review", "run_id": "r-1"]), "r-1")
        XCTAssertNil(LockScreenActions.opens(actionIdentifier: UNNotificationDefaultActionIdentifier,
                                             userInfo: ["act": "review", "run_id": "r-1"]))
        XCTAssertNil(LockScreenActions.opens(actionIdentifier: "bob.review.open",
                                             userInfo: ["act": "acknowledge", "run_id": "r-1"]))
        XCTAssertNil(LockScreenActions.opens(actionIdentifier: "bob.review.open",
                                             userInfo: ["act": "review", "run_id": "bad id!"]))
        XCTAssertNil(LockScreenActions.press(actionIdentifier: "bob.review.open",
                                             userInfo: ["act": "review", "run_id": "r-1"]))
    }

    func testQuestionBannerPressesAreOneReplyWrite() throws {
        let info: [AnyHashable: Any] = ["act": "question", "session_id": "s-1", "choices": 2, "offer": "ab12cd34ef56"]
        let typed = try XCTUnwrap(LockScreenActions.press(
            actionIdentifier: "bob.question.reply", userInfo: info, text: "  go ahead \n"))
        XCTAssertEqual(typed.action, PhoneActions.reply)
        XCTAssertEqual(typed.fields, ["session_id": "s-1", "text": "go ahead"])
        XCTAssertNil(LockScreenActions.press(actionIdentifier: "bob.question.reply",
                                             userInfo: info, text: "  \n"))
        let long = String(repeating: "x", count: 5000)
        XCTAssertEqual(LockScreenActions.press(actionIdentifier: "bob.question.reply",
                                               userInfo: info, text: long)?.fields["text"]?.count, 2000)
        let second = try XCTUnwrap(LockScreenActions.press(
            actionIdentifier: "bob.question.option.2", userInfo: info))
        XCTAssertEqual(second.action, PhoneActions.reply)
        XCTAssertEqual(second.fields, ["session_id": "s-1", "option": "2", "choices": "2", "offer": "ab12cd34ef56"])
        XCTAssertNil(LockScreenActions.press(actionIdentifier: "bob.question.option.3", userInfo: info))
        XCTAssertNil(LockScreenActions.press(actionIdentifier: "bob.question.option.1",
                                             userInfo: ["act": "question", "session_id": "s-1"]))
        // No offer stamp, no Option press: the Mac could not tell which offer it answered.
        XCTAssertNil(LockScreenActions.press(actionIdentifier: "bob.question.option.1",
                                             userInfo: ["act": "question", "session_id": "s-1", "choices": 2]))
        XCTAssertNil(LockScreenActions.press(actionIdentifier: "bob.question.option.1",
                                             userInfo: ["act": "question", "session_id": "s-1", "choices": 2, "offer": "bad id!"]))
        XCTAssertNil(LockScreenActions.press(actionIdentifier: "bob.question.option.1",
                                             userInfo: ["act": "acknowledge", "session_id": "s-1", "choices": 1, "offer": "ab12"]))
        XCTAssertNil(LockScreenActions.press(actionIdentifier: "bob.question.reply",
                                             userInfo: ["act": "acknowledge", "session_id": "s-1"], text: "hi"))
        XCTAssertNil(LockScreenActions.press(actionIdentifier: "bob.question.reply",
                                             userInfo: ["act": "question", "session_id": "bad id!"], text: "hi"))
        // Acknowledge rides the question category too, and is still a dismiss.
        XCTAssertEqual(LockScreenActions.press(actionIdentifier: "bob.acknowledge.press", userInfo: info)?.action,
                       PhoneActions.dismiss)
    }

    /// The away reminder's tap lands on the Dashboard with the connection
    /// panel asked for; the other landings ask for none.
    @MainActor
    func testTheReminderTapLandsOnTheConnectionPanel() {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: url) }
        let router = PhoneRouter(storageURL: url)
        router.pair(token: "a")
        router.openConnection()
        XCTAssertEqual(router.pendingTab, .dashboard)
        let spot = router.takeLanding(for: .dashboard)
        XCTAssertEqual(spot?.tab, "dashboard")
        XCTAssertEqual(spot?.connection, true)
        XCTAssertNil(router.takeWord(), "consumed on read")
        XCTAssertEqual(PhoneLanding.link("dashboard", sections: [])?.connection, false)
    }
}
