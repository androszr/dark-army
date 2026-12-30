import XCTest
@testable import BobPhone

/// Settings' words and lines (`SettingsRules`), the held alert answers and the
/// key's save, with no screen.
@MainActor
final class SettingsRulesTests: XCTestCase {

    private let now: Double = 1_700_000_000

    private func card(silent: Bool = false, unpaired: Bool = false, oldKey: Bool = false,
                      unsent: Int = 0, lease: Double = 0) -> SettingsRules.Card {
        SettingsRules.connectionCard(silent: silent, unpaired: unpaired, oldKey: oldKey,
                                     unsent: unsent, leaseExpiresAt: lease, now: now,
                                     until: "14:30")
    }

    // MARK: - the first card

    func testTheFirstCardInEachState() {
        XCTAssertEqual(card().title, "Connected to your Mac")
        XCTAssertFalse(card().warning)
        XCTAssertEqual(card(silent: true).title, "Your Mac is not answering")
        XCTAssertTrue(card(silent: true).warning)
        XCTAssertEqual(card(unpaired: true).title, "Not paired")
        XCTAssertEqual(card(unsent: 2).detail, "2 presses not sent")
        XCTAssertEqual(card(unsent: 1).detail, "1 press not sent")
        XCTAssertEqual(card(oldKey: true).detail, SettingsRules.oldKeyLine)
        XCTAssertEqual(card(lease: now + 60).detail, "Away access until 14:30")
        XCTAssertEqual(card(lease: now - 60).detail, "Away access has ended")
    }

    func testOnlyTheMostSeriousFactIsSaid() {
        let all = card(silent: true, oldKey: true, unsent: 3, lease: now - 60)
        XCTAssertEqual(all.detail, SettingsRules.oldKeyLine)
        XCTAssertEqual(card(unsent: 3, lease: now + 60).detail, "3 presses not sent")
    }

    // MARK: - the rows

    func testEveryRowsLineWithAndWithoutItsFact() {
        XCTAssertEqual(SettingsRules.noticesLine(.unknown), "What the iPhone lets through")
        XCTAssertEqual(SettingsRules.noticesTitle(.notAsked), "Turn on notifications")
        XCTAssertEqual(SettingsRules.noticesLine(.on), "On")
        XCTAssertEqual(SettingsRules.noticesLine(.off), "Off in the iPhone's settings")
        XCTAssertEqual(SettingsRules.accessLine(known: false, open: 0),
                       "Attempts your Mac refused")
        XCTAssertEqual(SettingsRules.accessLine(known: true, open: 0), "No open alerts")
        XCTAssertEqual(SettingsRules.accessLine(known: true, open: 1), "1 alert to look at")
        XCTAssertEqual(SettingsRules.accessLine(known: true, open: 2), "2 alerts to look at")
        let off = SettingsRules.Side(mode: "off")
        XCTAssertEqual(line(off, off), "Off")
        XCTAssertEqual(line(.init(mode: "1h", until: now + 60), off), "Reading until 14:30")
        XCTAssertEqual(line(off, .init(mode: "forever")), "Writing with no end")
        XCTAssertEqual(line(.init(mode: "forever"), .init(mode: "1h", until: now + 60)),
                       "Reading with no end, writing until 14:30")
        XCTAssertEqual(line(.init(mode: "1h", until: now - 1), off), "Reading ending")
    }

    private func line(_ read: SettingsRules.Side, _ write: SettingsRules.Side) -> String {
        SettingsRules.botLine(read: read, write: write, now: now, until: { _ in "14:30" })
    }

    func testTurnOffTakesWritingBeforeReading() {
        let on = SettingsRules.Side(mode: "forever")
        let off = SettingsRules.Side(mode: "off")
        XCTAssertEqual(SettingsRules.sidesToTurnOff(read: on, write: on), ["write", "read"])
        XCTAssertEqual(SettingsRules.sidesToTurnOff(read: on, write: off), ["read"])
        XCTAssertEqual(SettingsRules.sidesToTurnOff(read: off, write: off), [])
    }

    func testAGrantJustPastItsTimeHereIsStillTurnedOff() {
        let late = SettingsRules.Side(mode: "1h", until: now - 1)
        XCTAssertEqual(SettingsRules.sidesToTurnOff(read: .init(mode: "off"), write: late),
                       ["write"])
        XCTAssertEqual(line(.init(mode: "off"), late), "Writing ending")
    }

    func testTheForgetQuestionSaysWhatIsLost() {
        XCTAssertFalse(SettingsRules.forgetDetail(unsent: 0).contains("lost"))
        XCTAssertTrue(SettingsRules.forgetDetail(unsent: 1)
            .hasSuffix("1 press that was not sent is lost."))
        XCTAssertTrue(SettingsRules.forgetDetail(unsent: 4)
            .hasSuffix("4 presses that were not sent are lost."))
    }

    func testEveryPartOfTheOldPageHasAPageAtMostTwoStepsIn() {
        XCTAssertEqual(SettingsRules.OldPart.allCases.count, 12)
        for part in SettingsRules.OldPart.allCases {
            XCTAssertLessThanOrEqual(SettingsRules.place(of: part).steps, 2, "\(part)")
        }
    }

    // MARK: - refusals by day

    func testRefusalsSplitAtMidnightAndKeepTheirOrder() {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        // 2023-11-14 00:00:00 UTC.
        let midnight: Double = 1_699_920_000
        let days = SettingsRules.days([midnight + 60, midnight - 60, midnight - 120],
                                      at: { $0 }, now: midnight + 3600, calendar: calendar)
        XCTAssertEqual(days.map(\.title), ["Today", "Yesterday"])
        XCTAssertEqual(days[1].items, [midnight - 60, midnight - 120])
        XCTAssertEqual(SettingsRules.dayTitle(midnight - 3 * 86400, now: midnight + 60,
                                              calendar: calendar), "11 November")
    }

    // MARK: - an alert's answer

    func testWhatAnAlertsCardShows() {
        func stand(_ held: Bool, _ mark: String?, _ words: String?) -> SettingsRules.AlertStand {
            SettingsRules.alertStand(held: held, mark: mark, words: words)
        }
        XCTAssertEqual(stand(false, nil, nil), .idle)
        XCTAssertEqual(stand(true, nil, "old words"), .held)
        XCTAssertEqual(stand(false, "SENDING…", nil), .underWay("Sending…"))
        XCTAssertEqual(stand(false, "SENT", nil), .underWay("Sent. Waiting for your Mac."))
        XCTAssertEqual(SettingsRules.pressesLine(unsent: 2), "2 presses not sent")
        XCTAssertEqual(SettingsRules.pressesLine(unsent: 0), "Presses on this phone")
        XCTAssertEqual(stand(false, "NO ANSWER", nil), .underWay("Your Mac has not answered yet."))
        XCTAssertEqual(stand(false, nil, "no such alert"), .refused("no such alert"))
    }

    func testTwoAnswersWaitSideBySideAndOneIsTakenBack() async throws {
        let holds = VerdictHold(seconds: 0.05)
        var sent: [String] = []
        for id in ["a", "b"] {
            holds.hold(requestId: SettingsRules.alertScope(id), behavior: "send") {
                sent.append(id)
            }
        }
        XCTAssertNotNil(holds.behavior(for: "alert:a"))
        XCTAssertNotNil(holds.behavior(for: "alert:b"))
        holds.undo(requestId: "alert:a")
        try await Task.sleep(nanoseconds: 300_000_000)
        for _ in 0..<200 where sent.isEmpty {
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        XCTAssertEqual(sent, ["b"])
    }

    func testTheAnswerIsSettledOnceTheMacDropsTheAlert() throws {
        let effect = ReceiptLedger.effect(for: PhoneActions.accessAlertAck,
                                          fields: ["id": "x1"], scope: "alert:x1")
        XCTAssertEqual(effect, .alertGone(alertId: "x1"))
        var snapshot = try DemoShotsTests.mainFrame()
        snapshot.security = SecuritySection(available: true,
                                            alerts: [try alert("x1")])
        XCTAssertFalse(ReceiptLedger.landed(effect, in: snapshot))
        snapshot.security = SecuritySection(available: true, alerts: [])
        XCTAssertTrue(ReceiptLedger.landed(effect, in: snapshot))
        snapshot.security = SecuritySection(available: false, alerts: [])
        XCTAssertFalse(ReceiptLedger.landed(effect, in: snapshot))
    }

    private func alert(_ id: String) throws -> AccessAlert {
        try JSONDecoder().decode(AccessAlert.self,
                                 from: Data(#"{"id": "\#(id)", "text": "t"}"#.utf8))
    }

    func testAnAlertMissingBeforeSendingDoesNotDropThePress() throws {
        var snapshot = try DemoShotsTests.mainFrame()
        snapshot.security = SecuritySection(available: true, alerts: [])
        XCTAssertFalse(ReceiptLedger.evidenceBeforeSending(.alertGone(alertId: "x1"),
                                                           in: snapshot))
    }

    func testAStoppedAnswerClosesOnlyOnceTheMacDropsTheAlert() throws {
        let ledger = ReceiptLedger()
        ledger.forget()
        defer { ledger.forget() }
        var listed = try DemoShotsTests.mainFrame()
        listed.security = SecuritySection(available: true, alerts: [try alert("x1")])
        var dropped = listed
        dropped.security = SecuritySection(available: true, alerts: [])
        for surfaced in [false, true] {
            let sent = ledger.open(action: PhoneActions.accessAlertAck, scope: "alert:x1",
                                   fields: ["id": "x1"],
                                   effect: .alertGone(alertId: "x1"), pairingToken: "t")
            ledger.refuse(sent.id, detail: "no such thing", surfaced: surfaced)
            ledger.settled(against: listed)
            XCTAssertNotEqual(ledger.receipts.last?.state, .done)
            ledger.settled(against: dropped)
            XCTAssertEqual(ledger.receipts.last?.state, .done)
        }
    }

    func testAFullAlertListDoesNotCloseAStoppedAnswer() throws {
        var snapshot = try DemoShotsTests.mainFrame()
        let others = try (0..<ReceiptLedger.maxPublishedAlerts).map { try alert("n\($0)") }
        snapshot.security = SecuritySection(available: true, alerts: others)
        XCTAssertFalse(ReceiptLedger.alertAlreadyGone(stopped("no such thing"), in: snapshot))
        snapshot.security = SecuritySection(available: true, alerts: Array(others.dropLast()))
        XCTAssertTrue(ReceiptLedger.alertAlreadyGone(stopped("no such thing"), in: snapshot))
    }

    func testAnotherPairingsAnswerIsNeverClosedByThisMac() throws {
        var snapshot = try DemoShotsTests.mainFrame()
        snapshot.security = SecuritySection(available: true, alerts: [])
        XCTAssertFalse(ReceiptLedger.alertAlreadyGone(
            stopped(ReceiptLedger.otherPairingLine), in: snapshot))
    }

    private func stopped(_ why: String) -> Receipt {
        var receipt = Receipt(id: "r", action: PhoneActions.accessAlertAck, scope: "alert:x1",
                              fields: ["id": "x1"], effect: .alertGone(alertId: "x1"),
                              pairingToken: "t")
        receipt.state = .stuck
        receipt.lastError = why
        return receipt
    }

    func testAHyphenatedWordIsNotBrokenWhereDrawn() {
        XCTAssertEqual(SettingsRules.unbroken("over Wi-Fi - 2-3"),
                       "over Wi\u{2011}Fi - 2-3")
    }

    // MARK: - the key

    func testASaveThatFailsKeepsWhatWasTyped() {
        let failed = SettingsRules.afterSave(ok: false, typed: "typed")
        XCTAssertEqual(failed.draft, "typed")
        XCTAssertEqual(failed.outcome, .failed)
        let saved = SettingsRules.afterSave(ok: true, typed: "typed")
        XCTAssertEqual(saved.draft, "")
        XCTAssertEqual(saved.outcome, .saved)
    }
}
