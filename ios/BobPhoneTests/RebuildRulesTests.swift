import XCTest
@testable import BobPhone

/// Rebuild & restart on the phone: the words for each state — the held
/// picture, the stale stamp and the away door included — and the tolerant
/// decode of the `rebuild` section and an agent's `rebuild_offered`.
@MainActor
final class RebuildRulesTests: XCTestCase {
    private let utc = TimeZone(identifier: "UTC")!

    private func section(_ json: String) throws -> RebuildSection {
        try JSONDecoder().decode(RebuildSection.self, from: Data(json.utf8))
    }

    private func line(_ s: RebuildSection, connected: Bool = true, away: Bool = false,
                      awayAllowed: Bool = false, pressedAt: Double? = nil) -> String {
        RebuildRules.line(section: s, connected: connected, away: away,
                          awayAllowed: awayAllowed, pressedAt: pressedAt,
                          timeZone: utc)
    }

    // MARK: the words

    func testIdleShowsTheMacsLabel() {
        let s = RebuildSection(available: true, label: "Rebuild & Reload")
        XCTAssertEqual(line(s), "Rebuild & Reload")
    }

    func testIdleWithNoLabelFallsBackToTheTiles() {
        XCTAssertEqual(line(RebuildSection(available: true)), "Rebuild & restart")
    }

    func testAMacWithNothingToRebuildSaysSo() {
        XCTAssertEqual(line(RebuildSection()), RebuildRules.unavailableLine)
    }

    func testAwayOffersNothing() {
        let s = RebuildSection(available: true)
        XCTAssertEqual(line(s, away: true), RebuildRules.awayLine)
        XCTAssertFalse(RebuildRules.canPress(section: s, away: true))
    }

    func testAwayWithTheMarkerOffersThePress() {
        let s = RebuildSection(available: true, label: "Rebuild & Reload")
        XCTAssertEqual(line(s, away: true, awayAllowed: true), "Rebuild & Reload")
        XCTAssertTrue(RebuildRules.canPress(section: s, away: true, awayAllowed: true))
    }

    func testAwayWithTheMarkerStillRefusesWhileRebuilding() {
        let s = RebuildSection(available: true, rebuilding: true)
        XCTAssertFalse(RebuildRules.canPress(section: s, away: true, awayAllowed: true))
        XCTAssertEqual(line(s, away: true, awayAllowed: true), RebuildRules.rebuildingLine)
    }

    func testOfferedTable() {
        for available in [false, true] {
            for away in [false, true] {
                for allowed in [false, true] {
                    let s = RebuildSection(available: available)
                    XCTAssertEqual(
                        RebuildRules.offered(section: s, away: away, awayAllowed: allowed),
                        available && (!away || allowed))
                }
            }
        }
    }

    func testAwayArmedWarningSaysTheLinkDrops() {
        XCTAssertTrue(RebuildRules.awayArmedWarning.contains("You are away"))
        XCTAssertTrue(RebuildRules.awayArmedWarning.contains("drops off the link"))
    }

    func testRebuildingWarnsTheMacWillDrop() {
        let s = RebuildSection(available: true, rebuilding: true)
        XCTAssertEqual(line(s), RebuildRules.rebuildingLine)
        XCTAssertTrue(line(s).contains("Rebuilding…"))
        XCTAssertFalse(RebuildRules.canPress(section: s, away: false))
    }

    func testTheHeldPictureNeverClaimsRebuildingWhileTheLinkIsDown() {
        let s = RebuildSection(available: true, rebuilding: true)
        XCTAssertTrue(line(s, connected: false).contains("waiting for the Mac"))
        XCTAssertTrue(line(RebuildSection(available: true), connected: false,
                           pressedAt: 100).contains("waiting for the Mac"))
    }

    func testARestartingMacSaysWaitingAndOffersNoPress() {
        let s = RebuildSection(available: true, restarting: true)
        XCTAssertEqual(line(s), RebuildRules.waitingLine)
        XCTAssertFalse(RebuildRules.canPress(section: s, away: false))
    }

    func testAFreshSuccessSaysWhen() {
        // 14:32 UTC on 3 Oct 2026.
        let finished = 1_791_037_920.0
        let s = RebuildSection(available: true, lastOutcome: "ok",
                               lastFinishedAt: finished)
        XCTAssertEqual(line(s, pressedAt: finished - 60), "Rebuilt at 14:32")
    }

    func testAStaleStampIsNotThisPress() {
        let s = RebuildSection(available: true, lastOutcome: "ok",
                               lastFinishedAt: 1_000)
        let said = line(s, pressedAt: 2_000)
        XCTAssertFalse(said.contains("Rebuilt at"))
        XCTAssertEqual(said, RebuildRules.askedLine)
    }

    func testAStaleFailureIsNotThisPressEither() {
        let s = RebuildSection(available: true, lastOutcome: "failed",
                               lastFinishedAt: 1_000, lastError: "old")
        XCTAssertEqual(line(s, pressedAt: 2_000), RebuildRules.askedLine)
        XCTAssertFalse(RebuildRules.isFailure(section: s, pressedAt: 2_000))
    }

    func testAFailureShowsTheMacsWords() {
        let s = RebuildSection(available: true, lastOutcome: "failed",
                               lastFinishedAt: 3_000, lastError: "swift: error")
        XCTAssertEqual(line(s, pressedAt: 2_000), "Rebuild failed: swift: error")
        XCTAssertTrue(RebuildRules.isFailure(section: s, pressedAt: 2_000))
        XCTAssertEqual(line(s), "Rebuild failed: swift: error")
    }

    func testAFailureWithNoTextStillSaysFailed() {
        let s = RebuildSection(available: true, lastOutcome: "failed")
        XCTAssertEqual(line(s), "Rebuild failed")
    }

    // MARK: the steps and the question

    private func states(_ s: RebuildSection, connected: Bool = true,
                        pressedAt: Double? = 100) -> [RebuildRules.Step.State] {
        RebuildRules.steps(section: s, connected: connected, pressedAt: pressedAt).map(\.state)
    }

    func testTheStepsFollowWhatTheMacSends() {
        XCTAssertEqual(RebuildRules.steps(section: RebuildSection(), connected: true,
                                          pressedAt: 100).map(\.title),
                       ["Asked your Mac", "Building", "Restarting", "Back"])
        XCTAssertEqual(states(RebuildSection(available: true)),
                       [.done, .waiting, .waiting, .waiting])
        XCTAssertEqual(states(RebuildSection(available: true, rebuilding: true)),
                       [.done, .current, .waiting, .waiting])
        XCTAssertEqual(states(RebuildSection(available: true, restarting: true)),
                       [.done, .done, .current, .waiting])
        XCTAssertEqual(states(RebuildSection(available: true, lastOutcome: "ok",
                                             lastFinishedAt: 200)),
                       [.done, .done, .done, .done])
    }

    /// A dropped link is the restart, and ticks nothing on its own.
    func testADroppedLinkTicksNothing() {
        XCTAssertEqual(states(RebuildSection(available: true, rebuilding: true),
                              connected: false),
                       [.done, .waiting, .current, .waiting])
    }

    func testAStampFromLastWeekIsNeverBack() {
        let old = RebuildSection(available: true, lastOutcome: "ok", lastFinishedAt: 50)
        XCTAssertEqual(states(old), [.done, .waiting, .waiting, .waiting])
        XCTAssertEqual(states(old, pressedAt: nil), [.current, .waiting, .waiting, .waiting])
    }

    func testAFailureStopsAtBuilding() {
        let s = RebuildSection(available: true, lastOutcome: "failed",
                               lastFinishedAt: 200, lastError: "boom")
        XCTAssertEqual(states(s), [.done, .failed, .waiting, .waiting])
    }

    func testARunNobodyPressedHereStillFinishes() {
        let running = RebuildSection(available: true, rebuilding: true,
                                     startedAt: 500, lastFinishedAt: 100)
        let since = RebuildRules.since(section: running, pressedAt: nil)
        XCTAssertEqual(since, 500)
        // The restarted Mac sends no start stamp; the sheet holds its own.
        let done = RebuildSection(available: true, lastOutcome: "ok",
                                  lastFinishedAt: 560)
        XCTAssertEqual(RebuildRules.steps(section: done, connected: true,
                                          pressedAt: since).map(\.state),
                       [.done, .done, .done, .done])
    }

    func testARunNobodyPressedHereStillSaysItFailed() {
        let running = RebuildSection(available: true, rebuilding: true,
                                     lastFinishedAt: 100)
        let since = RebuildRules.since(section: running, pressedAt: nil)
        let failed = RebuildSection(available: true, lastOutcome: "failed",
                                    lastFinishedAt: 560, lastError: "no")
        XCTAssertEqual(RebuildRules.steps(section: failed, connected: true,
                                          pressedAt: since).map(\.state),
                       [.done, .failed, .waiting, .waiting])
        XCTAssertNil(RebuildRules.since(section: failed, pressedAt: nil))
    }

    /// The Mac drops `started_at` and dates the finish before it restarts,
    /// and comes back with the stamp's own, slightly earlier, time.
    func testStepsOpenedWhileTheMacRestartsReachBack() {
        let restarting = RebuildSection(available: true, restarting: true,
                                        lastOutcome: "ok", lastFinishedAt: 560)
        let since = RebuildRules.since(section: restarting, pressedAt: nil)
        XCTAssertEqual(RebuildRules.steps(section: restarting, connected: true,
                                          pressedAt: since).map(\.state),
                       [.done, .done, .current, .waiting])
        let back = RebuildSection(available: true, lastOutcome: "ok",
                                  lastFinishedAt: 559)
        XCTAssertEqual(RebuildRules.steps(section: back, connected: true,
                                          pressedAt: since).map(\.state),
                       [.done, .done, .done, .done])
    }

    /// A plain restart after an older failed build is not that failure again.
    func testAPlainRestartNeverShowsAnOlderFailure() {
        let restarting = RebuildSection(available: true, restarting: true,
                                        lastOutcome: "failed",
                                        lastFinishedAt: 100, lastError: "no")
        let since = RebuildRules.since(section: restarting, pressedAt: nil)
        XCTAssertEqual(RebuildRules.steps(section: restarting, connected: true,
                                          pressedAt: since).map(\.state),
                       [.done, .done, .current, .waiting])
        XCTAssertEqual(RebuildRules.steps(section: RebuildSection(available: true),
                                          connected: true,
                                          pressedAt: since).map(\.state),
                       [.done, .done, .done, .done])
    }

    func testTheRowSaysWhenItWasLastRebuilt() {
        let at = 1_791_037_920.0
        func row(_ s: RebuildSection, away: Bool = false, allowed: Bool = false,
                 now: Double) -> String {
            RebuildRules.rowLine(section: s, connected: true, away: away,
                                 awayAllowed: allowed, now: now, timeZone: utc)
        }
        let done = RebuildSection(available: true, lastOutcome: "ok", lastFinishedAt: at)
        XCTAssertEqual(row(done, now: at + 60), "Last rebuilt at 14:32")
        XCTAssertEqual(row(done, now: at + 3 * 86_400), "Last rebuilt on 3 Oct")
        XCTAssertEqual(row(RebuildSection(available: true), now: at), RebuildRules.rowIdle)
        XCTAssertEqual(row(done, away: true, now: at), RebuildRules.awayLine)
        XCTAssertEqual(row(RebuildSection(), now: at), RebuildRules.unavailableLine)
    }

    func testTheQuestionNamesTheWorkingAgentsAndTheAwayRisk() {
        let near = RebuildRules.ask(working: 4, away: false)
        XCTAssertTrue(near.contains("4 agents are working, and they keep going."))
        XCTAssertTrue(near.contains("about a minute"))
        XCTAssertFalse(RebuildRules.ask(working: 0, away: false).contains("working,"))
        XCTAssertTrue(RebuildRules.ask(working: 1, away: false).contains("1 agent is working"))
        XCTAssertTrue(RebuildRules.ask(working: 0, away: true)
            .hasPrefix(RebuildRules.awayArmedWarning))
    }

    // MARK: the decode

    func testTheSectionDecodesFromNothing() throws {
        let s = try section("{}")
        XCTAssertEqual(s, RebuildSection())
        XCTAssertFalse(s.available)
        XCTAssertNil(s.startedAt)
        XCTAssertNil(s.lastFinishedAt)
    }

    func testTheSectionDecodesEveryKey() throws {
        let s = try section("""
            {"available":true,"label":"Rebuild & Deploy","rebuilding":true,
             "started_at":5.5,"last_outcome":"ok","last_finished_at":9.0,
             "last_error":"x"}
            """)
        XCTAssertTrue(s.available)
        XCTAssertEqual(s.label, "Rebuild & Deploy")
        XCTAssertTrue(s.rebuilding)
        XCTAssertEqual(s.startedAt, 5.5)
        XCTAssertEqual(s.lastOutcome, "ok")
        XCTAssertEqual(s.lastFinishedAt, 9.0)
        XCTAssertEqual(s.lastError, "x")
    }

    func testWrongTypesNeverBlankTheSection() throws {
        let s = try section(#"{"available":"yes","started_at":"soon","label":3}"#)
        XCTAssertFalse(s.available)
        XCTAssertNil(s.startedAt)
        XCTAssertEqual(s.label, "")
    }

    func testAnAgentWithNoRebuildOfferedDecodesFalse() throws {
        let agent = try JSONDecoder().decode(
            Agent.self, from: Data(#"{"session_id":"s1"}"#.utf8))
        XCTAssertFalse(agent.rebuildOffered)
        let on = try JSONDecoder().decode(
            Agent.self, from: Data(#"{"session_id":"s1","rebuild_offered":true}"#.utf8))
        XCTAssertTrue(on.rebuildOffered)
    }

    func testTheSectionIsCarriedFromTheHeldPicture() {
        var held = Snapshot()
        held.rebuild = RebuildSection(available: true, label: "held")
        var fresh = Snapshot()
        XCTAssertTrue(fresh.carry("rebuild", from: held))
        XCTAssertEqual(fresh.rebuild.label, "held")
    }

    func testALostRebuildReplyIsNeverReplayed() {
        XCTAssertTrue(ReceiptLedger.neverReplayed.contains(PhoneActions.rebuildApp))
        XCTAssertFalse(ReceiptLedger.neverReplayed.contains(PhoneActions.stopSession))
        XCTAssertTrue(ReceiptLedger.phoneAuthored.contains(ReceiptLedger.notReplayedLine))
    }

    private func rebuildReceipt(_ ledger: ReceiptLedger) -> Receipt {
        ledger.open(action: PhoneActions.rebuildApp, scope: "", fields: [:],
                    effect: .none, pairingToken: "p")
    }

    func testAnAlreadySentRebuildIsNeverReplayed() {
        let ledger = ReceiptLedger()
        let sent = rebuildReceipt(ledger)
        XCTAssertTrue(ReceiptLedger.neverReplays(sent))
    }

    func testARetryOfAStuckRebuildIsSentOnce() {
        let ledger = ReceiptLedger()
        let sent = rebuildReceipt(ledger)
        ledger.gaveUp(sent.id, why: ReceiptLedger.notReplayedLine)
        ledger.retry(sent.id)
        let again = ledger.receipts.first { $0.action == PhoneActions.rebuildApp }!
        XCTAssertNotEqual(again.id, sent.id)
        XCTAssertEqual(again.attempts, 0)
        XCTAssertFalse(ReceiptLedger.neverReplays(again))
        ledger.markSending(again.id)
        let going = ledger.receipts.first { $0.id == again.id }!
        XCTAssertTrue(ReceiptLedger.neverReplays(going),
                      "once sent, a second sweep must not send it again")
    }

    func testARetryOfAStaleRebuildIsSentNotClosedTooOld() {
        let ledger = ReceiptLedger()
        defer { ledger.forget() }
        let sent = rebuildReceipt(ledger)
        let later = sent.createdAt + ReceiptLedger.replayWindow + 60
        XCTAssertEqual(ReceiptLedger.staleStop(for: sent, now: later),
                       ReceiptLedger.tooOldLine, "the first press would close")
        ledger.gaveUp(sent.id, why: ReceiptLedger.notReplayedLine)
        ledger.retry(sent.id, now: later)
        let again = ledger.receipts.first { $0.action == PhoneActions.rebuildApp }!
        XCTAssertNotEqual(again.id, sent.id)
        XCTAssertEqual(again.createdAt, later)
        XCTAssertEqual(again.attempts, 0)
        XCTAssertFalse(ReceiptLedger.neverReplays(again))
        XCTAssertNil(ReceiptLedger.staleStop(for: again, now: later))
        XCTAssertEqual(ReceiptLedger.nextSendable(in: ledger.receipts,
                                                  pairingToken: "p", now: later)?.id,
                       again.id, "the sweep would take it")
        ledger.markSending(again.id)
        let going = ledger.receipts.first { $0.id == again.id }!
        XCTAssertTrue(ReceiptLedger.neverReplays(going))
    }

    func testOtherVerbsAreNotAffected() {
        let ledger = ReceiptLedger()
        let other = ledger.open(action: PhoneActions.stopSession, scope: "s",
                                fields: [:], effect: .none, pairingToken: "p")
        XCTAssertFalse(ReceiptLedger.neverReplays(other))
    }

    /// The rebuild button is drawn only where the Mac can rebuild from here.
    func testTheButtonIsOfferedOnlyWhenTheMacCanRebuild() {
        let s = RebuildSection(available: true)
        XCTAssertFalse(RebuildRules.offered(section: RebuildSection(), away: false,
                                            awayAllowed: false))
        XCTAssertFalse(RebuildRules.offered(section: s, away: true, awayAllowed: false))
        XCTAssertTrue(RebuildRules.offered(section: s, away: true, awayAllowed: true))
    }
}
