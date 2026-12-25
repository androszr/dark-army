import UserNotifications
import XCTest
@testable import BobPhone

/// An answer given outside the app that did not reach the Mac is said out
/// loud once; one that did says nothing and clears the older notice.
final class AnswerNoticeTests: XCTestCase {

    private let allow = LockScreenActions.Press(
        action: PhoneActions.permissionVerdict,
        fields: ["request_id": "r1", "behavior": "allow"])

    func testAPressThatDidNotLandPostsOneNotice() async {
        var posted: [UNNotificationRequest] = []
        await AnswerNotice.after(landed: false, press: allow, userInfo: ["session_id": "s1"],
                                 post: { posted.append($0) }, remove: { _ in })
        XCTAssertEqual(posted.map(\.content.title), ["Your answer did not arrive"])
    }

    private func run(landed: Bool, userInfo: [AnyHashable: Any],
                     press: LockScreenActions.Press?) async -> (posted: [UNNotificationRequest],
                                                                removed: [String]) {
        var posted: [UNNotificationRequest] = []
        var removed: [String] = []
        await AnswerNotice.after(landed: landed, press: press, userInfo: userInfo,
                                 post: { posted.append($0) }, remove: { removed += $0 })
        return (posted, removed)
    }

    func testALandedPressPostsNothingAndClearsTheOlderNotice() async {
        let out = await run(landed: true, userInfo: ["session_id": "s1"], press: allow)
        XCTAssertTrue(out.posted.isEmpty)
        XCTAssertEqual(out.removed, ["answer-notice.s1"])
    }

    func testAPressWithNoValidIdsPostsNothing() async {
        for info in [[:], ["session_id": ""], ["session_id": "a b"]] as [[AnyHashable: Any]] {
            let out = await run(landed: false, userInfo: info, press: allow)
            XCTAssertTrue(out.posted.isEmpty, "\(info)")
        }
        let none = await run(landed: false, userInfo: ["session_id": "s1"], press: nil)
        XCTAssertTrue(none.posted.isEmpty)
    }

    func testTwoFailuresForOneSessionShareAnIdentifier() async {
        let first = await run(landed: false, userInfo: ["session_id": "s1"], press: allow)
        let second = await run(landed: false, userInfo: ["session_id": "s1"], press: allow)
        XCTAssertEqual(first.posted.map(\.identifier), second.posted.map(\.identifier))
    }

    func testTheNoticeCarriesNoAskWordsAndOnlyItsIds() throws {
        let content = try XCTUnwrap(AnswerNotice.content(press: allow, userInfo: [
            "session_id": "s1", "receipt_id": "00000000-0000-4000-8000-000000000001",
            "destination_version": 1, "aps": ["alert": "rm -rf"], "text": "rm -rf",
        ]))
        XCTAssertEqual(content.body, "Tap to see what is waiting.")
        XCTAssertEqual(Set(content.userInfo.keys.compactMap { $0 as? String }),
                       ["session_id", "receipt_id", "destination_version"])
    }

    func testATapWithoutAReceiptOpensTheWaiterAndWithOneLeavesItToTheRoute() {
        let id = AnswerNotice.identifier(session: "s1")
        XCTAssertEqual(AnswerNotice.target(identifier: id, userInfo: ["session_id": "s1"]),
                       FleetLinks.waiter(kind: "", runId: "", sessionId: "s1"))
        XCTAssertNil(AnswerNotice.target(identifier: id, userInfo: [
            "session_id": "s1", "destination_version": 1,
            "receipt_id": "00000000-0000-4000-8000-000000000001",
        ]))
        XCTAssertNil(AnswerNotice.target(identifier: "other", userInfo: ["session_id": "s1"]))
    }

    /// A locked phone's press from a widget never reaches the Mac: it is said.
    @MainActor
    func testALockedPhonesIntentPressGivesOneNotice() async {
        let available = IntentWrite.protectedDataAvailable
        let notify = IntentWrite.notify
        defer {
            IntentWrite.protectedDataAvailable = available
            IntentWrite.notify = notify
        }
        var told: [Bool] = []
        IntentWrite.protectedDataAvailable = { false }
        IntentWrite.notify = { landed, _, _ in told.append(landed) }
        let landed = await IntentWrite.send(.allow, sessionId: "s1", requestId: "r1")
        XCTAssertFalse(landed)
        XCTAssertEqual(told, [false])
    }

    /// iOS gives a button about 30 s, and the notice is posted after the
    /// send returns: a walk that never answers is given up inside that.
    @MainActor
    func testASendThatNeverAnswersIsGivenUpInsideTheWindow() async {
        XCTAssertLessThanOrEqual(PhoneClient.lockScreenBudget, 25)
        var held: CheckedContinuation<Bool, Never>?
        // A leg that ignores cancellation: the wait must still end.
        let landed = await PhoneClient.answered(within: 0.2) {
            await withCheckedContinuation { held = $0 }
        }
        XCTAssertFalse(landed)
        held?.resume(returning: true)
        let quick = await PhoneClient.answered(within: 5) { true }
        XCTAssertTrue(quick)
    }

    func testTheAwayReminderNamesTheDayAndOpensTheConnection() {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        let noon = Date(timeIntervalSince1970: 1_700_049_600)
        XCTAssertEqual(LeaseReminder.title(expiresAt: noon.timeIntervalSince1970 + 3600,
                                           firingAt: noon, calendar: calendar),
                       "Away access ends today")
        XCTAssertEqual(LeaseReminder.title(expiresAt: noon.timeIntervalSince1970 + 13 * 3600,
                                           firingAt: noon, calendar: calendar),
                       "Away access ends tomorrow")
        XCTAssertTrue(LeaseReminder.isTap(identifier: LeaseReminder.identifier))
        XCTAssertFalse(LeaseReminder.isTap(identifier: "answer-notice.s1"))
    }
}
