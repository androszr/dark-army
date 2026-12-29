import XCTest
@testable import BobPhone

/// The phone's own usage notes: the rules, the queue file and the labels a
/// link carries. Forged names are tested on the Mac side
/// (`host/tests/test_phone_analytics.py`).
@MainActor
final class PhoneAnalyticsTests: XCTestCase {
    private func tempURL() -> URL {
        FileManager.default.temporaryDirectory
            .appendingPathComponent("analytics-\(UUID().uuidString).json")
    }

    private func event(_ n: Int) -> PhoneAnalyticsEvent {
        PhoneAnalyticsEvent(name: "phone_refreshed", props: ["screen": .word("board"), "n": .number(n)],
                            at: 1_700_000_000 + Double(n))
    }

    // MARK: the queue

    func testTheQueueDropsTheOldestPastTwoHundred() {
        let events = (0..<250).map(event)
        let kept = PhoneAnalyticsRules.trim(events)
        XCTAssertEqual(kept.count, 200)
        XCTAssertEqual(kept.first, events[50])
        XCTAssertEqual(kept.last, events[249])
        XCTAssertEqual(PhoneAnalyticsRules.trim(Array(events.prefix(10))).count, 10)
    }

    func testTheStoreKeepsOnlyWhileTheMacIsCollecting() {
        let store = PhoneAnalyticsStore(url: tempURL())
        store.adopt(token: "token-a")
        XCTAssertFalse(store.append(event(1)), "nothing is kept until the Mac says so")
        store.setCollecting(true)
        XCTAssertTrue(store.append(event(1)))
        XCTAssertEqual(store.file.events.count, 1)
        store.setCollecting(false)
        XCTAssertTrue(store.file.events.isEmpty, "off empties the queue")
        XCTAssertFalse(store.append(event(2)))
    }

    func testTheStoreReloadsAfterReinitAndIsDeletedByForget() throws {
        let url = tempURL()
        defer { try? FileManager.default.removeItem(at: url) }
        let store = PhoneAnalyticsStore(url: url)
        store.adopt(token: "token-a")
        store.setCollecting(true)
        store.append(event(1))
        store.append(event(2))
        store.save()
        XCTAssertTrue(FileManager.default.fileExists(atPath: url.path))
        let text = try String(contentsOf: url, encoding: .utf8)
        XCTAssertFalse(text.contains("token-a"), "the file carries a hash, never the token")

        let again = PhoneAnalyticsStore(url: url)
        again.adopt(token: "token-a")
        XCTAssertEqual(again.file.events.count, 2)
        XCTAssertTrue(again.file.collecting)

        again.forget()
        XCTAssertFalse(FileManager.default.fileExists(atPath: url.path))
        XCTAssertTrue(again.file.events.isEmpty)
    }

    func testAnotherPairingsFileIsDroppedOnAdopt() {
        let url = tempURL()
        defer { try? FileManager.default.removeItem(at: url) }
        let store = PhoneAnalyticsStore(url: url)
        store.adopt(token: "token-a")
        store.setCollecting(true)
        store.append(event(1))
        store.save()

        let other = PhoneAnalyticsStore(url: url)
        other.adopt(token: "token-b")
        XCTAssertTrue(other.file.events.isEmpty)
        XCTAssertFalse(other.file.collecting)
        XCTAssertFalse(FileManager.default.fileExists(atPath: url.path))
    }

    func testATornFileReadsAsEmpty() throws {
        let url = tempURL()
        defer { try? FileManager.default.removeItem(at: url) }
        try Data("{not json".utf8).write(to: url)
        let store = PhoneAnalyticsStore(url: url)
        store.adopt(token: "token-a")
        XCTAssertTrue(store.file.events.isEmpty)
    }

    // MARK: when a send is due

    func testTheFlushIsDueAfterTwoMinutesOrAFullBatchAfterThirtySeconds() {
        let t0 = Date(timeIntervalSince1970: 1_700_000_000)
        func due(_ queued: Int, _ since: TimeInterval, failures: Int = 0, inFlight: Bool = false) -> Bool {
            PhoneAnalyticsRules.flushDue(queued: queued, inFlight: inFlight, lastAttempt: t0,
                                         failures: failures, now: t0.addingTimeInterval(since))
        }
        XCTAssertFalse(due(0, 600), "nothing queued")
        XCTAssertFalse(due(5, 119))
        XCTAssertTrue(due(5, 120))
        XCTAssertFalse(due(49, 60))
        XCTAssertFalse(due(50, 29))
        XCTAssertTrue(due(50, 30))
        XCTAssertFalse(due(50, 600, inFlight: true))
        XCTAssertTrue(PhoneAnalyticsRules.flushDue(queued: 1, inFlight: false, lastAttempt: nil,
                                                   failures: 0, now: t0), "the first send waits for nobody")
    }

    func testFailuresDoubleTheGapUpToFifteenMinutes() {
        XCTAssertEqual(PhoneAnalyticsRules.gap(base: 120, failures: 0), 120)
        XCTAssertEqual(PhoneAnalyticsRules.gap(base: 120, failures: 1), 240)
        XCTAssertEqual(PhoneAnalyticsRules.gap(base: 120, failures: 2), 480)
        XCTAssertEqual(PhoneAnalyticsRules.gap(base: 120, failures: 3), 900)
        XCTAssertEqual(PhoneAnalyticsRules.gap(base: 120, failures: 40), 900)
    }

    // MARK: the screen

    func testTheScreenIsTheTopSheetThenTheOverlayThenTheMenuThenTheTab() {
        typealias R = PhoneAnalyticsRules
        XCTAssertEqual(R.derive(sheet: "card", overlay: "composer", menu: "history", tab: "menu"), .sheetCard)
        XCTAssertEqual(R.derive(sheet: "catchUp", overlay: nil, menu: nil, tab: "board"), .sheetCatchUp)
        XCTAssertEqual(R.derive(sheet: "workFile", overlay: nil, menu: nil, tab: "board"), .sheetWorkFile)
        XCTAssertEqual(R.derive(sheet: nil, overlay: "composer", menu: "history", tab: "menu"), .composer)
        XCTAssertEqual(R.derive(sheet: nil, overlay: "needs_you", menu: nil, tab: "dashboard"), .needsYou)
        XCTAssertEqual(R.derive(sheet: nil, overlay: "chief_questions", menu: nil, tab: "chief"),
                       .chiefQuestions)
        XCTAssertEqual(R.derive(sheet: nil, overlay: "comm", menu: nil, tab: "fleet"), .comm)
        XCTAssertEqual(R.derive(sheet: nil, overlay: nil, menu: "designSystem", tab: "menu"), .menuDesignSystem)
        XCTAssertEqual(R.derive(sheet: nil, overlay: nil, menu: "usage", tab: "menu"), .usage)
        XCTAssertEqual(R.derive(sheet: nil, overlay: nil, menu: "accounts", tab: "menu"), .other)
        XCTAssertEqual(R.derive(sheet: nil, overlay: nil, menu: "maintenance", tab: "menu"), .other)
        XCTAssertEqual(R.derive(sheet: nil, overlay: nil, menu: "yourMac", tab: "menu"), .menuYourMac)
        XCTAssertEqual(R.derive(sheet: nil, overlay: "menu_your_mac", menu: nil, tab: "dashboard"), .menuYourMac)
        XCTAssertEqual(R.derive(sheet: nil, overlay: nil, menu: nil, tab: "comm"), .comm)
        XCTAssertEqual(R.derive(sheet: nil, overlay: nil, menu: "comm", tab: "menu"), .comm)
        XCTAssertEqual(R.derive(sheet: nil, overlay: nil, menu: "fleet", tab: "menu"), .fleet)
        XCTAssertEqual(R.derive(sheet: nil, overlay: nil, menu: nil, tab: "chief"), .chief)
        XCTAssertEqual(R.derive(sheet: nil, overlay: nil, menu: nil, tab: "nonsense"), .other)
    }

    func testEveryTabMenuSectionAndSheetKindHasAScreen() {
        for tab in PhoneTab.allCases {
            XCTAssertNotEqual(PhoneAnalyticsRules.derive(sheet: nil, overlay: nil, menu: nil, tab: tab.rawValue), .other)
        }
        for section in MenuSection.onGrid where section != .accounts && section != .maintenance {
            XCTAssertNotEqual(PhoneAnalyticsRules.derive(sheet: nil, overlay: nil, menu: section.rawValue, tab: "menu"),
                              .other, section.rawValue)
        }
        for kind in PhoneSheetKind.allCases {
            XCTAssertNotEqual(PhoneAnalyticsRules.derive(sheet: kind.rawValue, overlay: nil, menu: nil, tab: "board"),
                              .other, kind.rawValue)
        }
    }

    func testAScreenChangeNotesTheOldScreenWithItsDuration() {
        var clock = Date(timeIntervalSince1970: 1_700_000_000)
        let notes = PhoneAnalytics(url: tempURL(), now: { clock })
        notes.adopt("token-a")
        notes.noteCollecting(true)
        notes.setForeground(true)
        clock = clock.addingTimeInterval(7)
        notes.setTab("board")
        let viewed = notes.store.file.events.first { $0.name == "phone_screen_viewed" }
        XCTAssertEqual(viewed?.props["screen"], .word("dashboard"))
        XCTAssertEqual(viewed?.props["duration_seconds"], .number(7))
        XCTAssertEqual(viewed?.props["via"], .word("tap"))
    }

    func testNothingIsNotedWhileTheMacIsNotCollecting() {
        var clock = Date(timeIntervalSince1970: 1_700_000_000)
        let notes = PhoneAnalytics(url: tempURL(), now: { clock })
        notes.adopt("token-a")
        notes.setForeground(true)
        clock = clock.addingTimeInterval(7)
        notes.setTab("board")
        notes.pulled()
        notes.pressesDiscarded("all", count: 3)
        XCTAssertEqual(notes.queued, 0)
        notes.noteCollecting(true)
        notes.pressesDiscarded("all", count: 3)
        XCTAssertEqual(notes.queued, 1)
    }

    func testAFailedOpeningIsKeptAndSentLater() throws {
        let notes = PhoneAnalytics(url: tempURL(), now: { Date() })
        notes.adopt("t")
        notes.noteCollecting(true)
        var opening = OpeningRecord()
        opening.begin(now: Date(timeIntervalSince1970: 0), cold: true)
        opening.note(trouble: .macSilent)
        let ended = try XCTUnwrap(opening.end(.gaveUp, route: "none",
                                              now: Date(timeIntervalSince1970: 61), lineHeld: false))
        notes.openingEnded(ended)
        XCTAssertEqual(notes.queued, 1)
        let batch = try XCTUnwrap(notes.nextBatch())
        let row = try XCTUnwrap((batch.body["events"] as? [[String: Any]])?.first)
        XCTAssertEqual(row["event"] as? String, "phone_opening_ended")
        let props = try XCTUnwrap(row["props"] as? [String: Any])
        XCTAssertEqual(props["outcome"] as? String, "gave_up")
        XCTAssertEqual(props["trouble"] as? String, "mac_silent")
        XCTAssertEqual(props["seconds"] as? Int, 61)
        notes.settle(batch, status: 0, body: nil)
        XCTAssertEqual(notes.queued, 1, "kept until the Mac answers")
    }

    func testAnUndoIsNotedWithItsKind() {
        let notes = PhoneAnalytics(url: tempURL(), now: { Date() })
        notes.adopt("token-a")
        notes.noteCollecting(true)
        notes.setForeground(true)
        notes.undoPressed("answer")
        let undone = notes.store.file.events.first { $0.name == "phone_undo_pressed" }
        XCTAssertEqual(undone?.props, ["action": .word("answer")])
    }

    func testALockIsNotASheetClose() {
        var clock = Date(timeIntervalSince1970: 1_700_000_000)
        let notes = PhoneAnalytics(url: tempURL(), now: { clock })
        notes.adopt("token-a")
        notes.noteCollecting(true)
        notes.setForeground(true)
        notes.sheetTop(.card)
        clock = clock.addingTimeInterval(3)
        notes.setForeground(false)
        notes.sheetTop(nil)
        XCTAssertFalse(notes.store.file.events.contains { $0.name == "phone_sheet_closed" })
        notes.setForeground(true)
        notes.sheetTop(.agent)
        clock = clock.addingTimeInterval(0.15)
        notes.sheetDrawn()
        // A later appearance in the same trail changes nothing.
        clock = clock.addingTimeInterval(2)
        notes.sheetDrawn()
        notes.notePress()
        notes.sheetTop(nil)
        let closed = notes.store.file.events.first { $0.name == "phone_sheet_closed" }
        XCTAssertEqual(closed?.props["kind"], .word("agent"))
        XCTAssertEqual(closed?.props["acted"], .flag(true))
        XCTAssertEqual(closed?.props["open_wait"], .word("lt_300"))
        XCTAssertNotNil(closed?.props["low_power"])
        // A sheet that never appeared carries no wait.
        notes.sheetTop(.card)
        notes.sheetTop(nil)
        let unseen = notes.store.file.events.last { $0.name == "phone_sheet_closed" }
        XCTAssertNil(unseen?.props["open_wait"])
    }

    func testABundleCarriesAgesNotClockReadingsAndNoIds() throws {
        var clock = Date(timeIntervalSince1970: 1_700_000_000)
        let notes = PhoneAnalytics(url: tempURL(), now: { clock })
        notes.adopt("token-a")
        notes.noteCollecting(true)
        notes.setForeground(true)
        notes.pulled()
        clock = clock.addingTimeInterval(2.5)
        let batch = try XCTUnwrap(notes.nextBatch())
        let rows = try XCTUnwrap(batch.body["events"] as? [[String: Any]])
        XCTAssertEqual(rows.count, 1)
        XCTAssertEqual(rows[0]["age_ms"] as? Int, 2500)
        XCTAssertEqual(Set(rows[0].keys), ["event", "props", "age_ms"])
        XCTAssertNotNil(UUID(uuidString: try XCTUnwrap(batch.body["batch"] as? String)))
        XCTAssertNil(notes.nextBatch(), "one in flight at a time")
        let reply = Data(#"{"ok":true,"accepted":1,"collecting":true}"#.utf8)
        notes.settle(batch, status: 200, body: reply)
        XCTAssertEqual(notes.queued, 0)
    }

    func testARetryAfterNoAnswerReusesTheBatchIdAndASettledOneGetsANewId() throws {
        var clock = Date(timeIntervalSince1970: 1_700_000_000)
        let notes = PhoneAnalytics(url: tempURL(), now: { clock })
        notes.adopt("token-a")
        notes.noteCollecting(true)
        notes.setForeground(true)
        notes.pulled()
        let first = try XCTUnwrap(notes.nextBatch())
        notes.settle(first, status: 0, body: nil)
        notes.pulled()
        clock = clock.addingTimeInterval(600)
        let retry = try XCTUnwrap(notes.nextBatch())
        XCTAssertEqual(retry.id, first.id, "a lost answer is resent under the same id")
        XCTAssertEqual(retry.ids, first.ids, "and carries only the notes the Mac may have seen")
        notes.settle(retry, status: 200, body: Data(#"{"ok":true,"collecting":true}"#.utf8))
        clock = clock.addingTimeInterval(600)
        let next = try XCTUnwrap(notes.nextBatch())
        XCTAssertNotEqual(next.id, first.id)
    }

    func testAReplyThatSaysNotCollectingEmptiesTheQueueAndAFailureKeepsIt() throws {
        var clock = Date(timeIntervalSince1970: 1_700_000_000)
        let notes = PhoneAnalytics(url: tempURL(), now: { clock })
        notes.adopt("token-a")
        notes.noteCollecting(true)
        notes.setForeground(true)
        notes.pulled()
        var batch = try XCTUnwrap(notes.nextBatch())
        notes.settle(batch, status: 404, body: nil)
        XCTAssertEqual(notes.queued, 1, "an older Mac keeps the notes and the backoff runs")
        clock = clock.addingTimeInterval(240)
        batch = try XCTUnwrap(notes.nextBatch())
        notes.settle(batch, status: 200, body: Data(#"{"ok":true,"collecting":false}"#.utf8))
        XCTAssertFalse(notes.collecting)
        XCTAssertEqual(notes.queued, 0)
    }

    // MARK: failures

    func testTheStatusToReasonTable() {
        XCTAssertEqual(PhoneAnalyticsRules.reason(forStatus: 401), "refused")
        XCTAssertEqual(PhoneAnalyticsRules.reason(forStatus: 403), "refused")
        XCTAssertEqual(PhoneAnalyticsRules.reason(forStatus: 409), "conflict")
        XCTAssertEqual(PhoneAnalyticsRules.reason(forStatus: 413), "too_large")
        XCTAssertEqual(PhoneAnalyticsRules.reason(forStatus: 429), "rate")
        XCTAssertEqual(PhoneAnalyticsRules.reason(forStatus: 503), "server")
        XCTAssertEqual(PhoneAnalyticsRules.reason(forStatus: 0), "no_answer")
        XCTAssertEqual(PhoneAnalyticsRules.reason(forStatus: 418), "other")
    }

    func testWhichFailuresAreNoted() {
        XCTAssertFalse(PhoneAnalyticsRules.noteworthy(kind: "log", status: 200))
        XCTAssertFalse(PhoneAnalyticsRules.noteworthy(kind: "log", status: 404))
        XCTAssertFalse(PhoneAnalyticsRules.noteworthy(kind: "analytics", status: 500))
        XCTAssertFalse(PhoneAnalyticsRules.noteworthy(kind: "state", status: 0))
        XCTAssertTrue(PhoneAnalyticsRules.noteworthy(kind: "action", status: 409))
        XCTAssertEqual(PhoneAnalyticsRules.requestKind("card"), "card")
        XCTAssertEqual(PhoneAnalyticsRules.requestKind("something_new"), "other")
    }

    func testAFailureIsNotedOncePerKindAndReasonPerTenMinutes() {
        var throttle = PhoneAnalyticsRules.FailureThrottle()
        let t0 = Date(timeIntervalSince1970: 1_700_000_000)
        XCTAssertTrue(throttle.allows(kind: "card", reason: "server", now: t0))
        XCTAssertFalse(throttle.allows(kind: "card", reason: "server", now: t0.addingTimeInterval(599)))
        XCTAssertTrue(throttle.allows(kind: "card", reason: "rate", now: t0.addingTimeInterval(1)))
        XCTAssertTrue(throttle.allows(kind: "log", reason: "server", now: t0.addingTimeInterval(1)))
        XCTAssertTrue(throttle.allows(kind: "card", reason: "server", now: t0.addingTimeInterval(600)))
    }

    func testTheThrottleSplitsOnTheKindOfRefusal() {
        var throttle = PhoneAnalyticsRules.FailureThrottle()
        let t0 = Date(timeIntervalSince1970: 1_700_000_000)
        XCTAssertTrue(throttle.allows(kind: "action", reason: "conflict", refusal: "busy", now: t0))
        XCTAssertFalse(throttle.allows(kind: "action", reason: "conflict", refusal: "busy",
                                       now: t0.addingTimeInterval(5)))
        XCTAssertTrue(throttle.allows(kind: "action", reason: "conflict", refusal: "stale",
                                      now: t0.addingTimeInterval(5)))
    }

    func testDurationsClampIntoTheMacsRange() {
        XCTAssertEqual(PhoneAnalyticsRules.clampSeconds(-4), 0)
        XCTAssertEqual(PhoneAnalyticsRules.clampSeconds(.nan), 0)
        XCTAssertEqual(PhoneAnalyticsRules.clampSeconds(12.9), 12)
        XCTAssertEqual(PhoneAnalyticsRules.clampSeconds(99_999), 3600)
        XCTAssertEqual(PhoneAnalyticsRules.clampSeconds(99_999, upTo: 86400), 86400)
    }

    // MARK: how the app was opened

    func testALinkCarriesItsEntryAndAnUnknownOneIsALink() throws {
        for entry in [FleetLinks.Entry.direct, .widget, .liveActivity, .control, .notification, .link] {
            let url = FleetLinks.tagged(try XCTUnwrap(URL(string: "bobphone://board")), from: entry)
            XCTAssertEqual(FleetLinks.entry(of: url), entry)
        }
        XCTAssertEqual(FleetLinks.entry(of: try XCTUnwrap(URL(string: "bobphone://board"))), .link)
        XCTAssertEqual(FleetLinks.entry(of: try XCTUnwrap(URL(string: "bobphone://board?from=teleporter"))), .link)
        let both = try XCTUnwrap(FleetLinks.agent("s-1", from: .widget))
        XCTAssertEqual(URLComponents(url: both, resolvingAgainstBaseURL: false)?.queryItems?.count, 2)
    }

    func testTheProducersCarryTheRightEntry() throws {
        XCTAssertEqual(FleetLinks.entry(of: try XCTUnwrap(FleetLinks.agent("s-1"))), .widget)
        XCTAssertEqual(FleetLinks.entry(of: try XCTUnwrap(FleetLinks.review("r-1"))), .widget)
        XCTAssertEqual(FleetLinks.entry(of: try XCTUnwrap(FleetLinks.waiter(kind: "question", runId: "", sessionId: "s-1"))),
                       .liveActivity)
        XCTAssertEqual(FleetLinks.entry(of: try XCTUnwrap(FleetLinks.waiter(kind: "picks", runId: "r-1", sessionId: "s-1"))),
                       .liveActivity)
        XCTAssertEqual(FleetLinks.entry(of: FleetLinks.needsYouURL), .control)
        XCTAssertEqual(FleetLinks.entry(of: FleetLinks.newCardURL), .control)
        XCTAssertEqual(FleetLinks.entry(of: FleetLinks.boardURL), .widget)
        XCTAssertEqual(FleetLinks.entry(of: FleetLinks.card("c1")), .widget)
        XCTAssertEqual(FleetLinks.entry(of: FleetLinks.stage("done")), .widget)
    }

    func testATaggedLinkStillLandsOnTheSameTab() throws {
        let router = PhoneRouter(storageURL: tempURL(), reader: { _ in throw CocoaError(.fileReadNoSuchFile) })
        router.open(FleetLinks.tagged(try XCTUnwrap(URL(string: "bobphone://needs")), from: .widget))
        XCTAssertEqual(router.pendingTab, .dashboard)
        router.open(try XCTUnwrap(FleetLinks.agent("s-9", from: .liveActivity)))
        XCTAssertEqual(router.pendingTab, .fleet)
        XCTAssertEqual(router.takeSession(front: .fleet, heard: nil) { $0 }, "s-9")
        router.open(FleetLinks.newCardURL)
        XCTAssertEqual(router.pendingTab, .board)
    }

    /// A link on a cold start waits for the Mac's first answer, and for
    /// nothing after it.
    func testALinkWaitsForItsAgentUntilTheMacHasAnswered() throws {
        let router = PhoneRouter(storageURL: tempURL(), reader: { _ in throw CocoaError(.fileReadNoSuchFile) })
        let link = try XCTUnwrap(FleetLinks.agent("s-9", from: .widget))
        let later = Date().addingTimeInterval(5)
        let none: (String) -> String? = { _ in nil }
        router.open(link)
        XCTAssertNil(router.takeSession(front: .fleet, heard: nil, listed: none))
        XCTAssertNil(router.takeSession(front: .fleet, heard: .distantPast, listed: none))
        XCTAssertEqual(router.takeSession(front: .fleet, heard: later) { $0 }, "s-9")
        XCTAssertNil(router.takeSession(front: .fleet, heard: later) { $0 }, "once")
        // An answer without the agent, another tab and a minute each end it.
        router.open(link)
        XCTAssertNil(router.takeSession(front: .fleet, heard: later, listed: none))
        XCTAssertNil(router.takeSession(front: .fleet, heard: later) { $0 })
        router.open(link)
        XCTAssertNil(router.takeSession(front: .board, heard: nil) { $0 })
        XCTAssertNil(router.takeSession(front: .fleet, heard: nil) { $0 })
        router.open(link)
        XCTAssertNil(router.takeSession(front: .fleet, heard: nil,
                                        now: Date().addingTimeInterval(61)) { $0 })
        // A named card waits the same way, on the Board; a stage is chosen.
        let card = FleetLinks.card("c-9")
        router.open(card)
        XCTAssertEqual(router.pendingTab, .board)
        XCTAssertNil(router.takeCard(front: .board, heard: nil, listed: none))
        XCTAssertEqual(router.takeCard(front: .board, heard: later) { $0 }, "c-9")
        XCTAssertNil(router.takeCard(front: .board, heard: later) { $0 }, "once")
        router.open(card)
        XCTAssertNil(router.takeCard(front: .board, heard: later, listed: none))
        XCTAssertNil(router.takeCard(front: .board, heard: later) { $0 })
        // While cards are still being read the caller passes no answer, so
        // the link holds; a failed read is not waited for.
        XCTAssertTrue(PhoneRouter.cardsPending(doneWithheld: true, doneFailed: false,
                                               leftOutOwed: false, leftOutFailed: false))
        XCTAssertTrue(PhoneRouter.cardsPending(doneWithheld: false, doneFailed: false,
                                               leftOutOwed: true, leftOutFailed: false))
        XCTAssertFalse(PhoneRouter.cardsPending(doneWithheld: true, doneFailed: true,
                                                leftOutOwed: true, leftOutFailed: true))
        router.open(card)
        XCTAssertNil(router.takeCard(front: .fleet, heard: nil) { $0 })
        router.open(card)
        XCTAssertNil(router.takeCard(front: nil, heard: nil) { $0 })
        router.open(FleetLinks.stage("in_progress"))
        XCTAssertEqual(router.pendingTab, .board)
        XCTAssertEqual(router.takeBoardStage(), .active)
        router.open(try XCTUnwrap(URL(string: "bobphone://board?stage=nonsense")))
        XCTAssertEqual(router.pendingTab, .board)
        XCTAssertNil(router.takeBoardStage())
    }
}
