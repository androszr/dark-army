import XCTest
@testable import BobPhone

/// Buttons without opening the app, the app's half: the card carries the
/// open ask's id, a button maps to exactly the banner's one write, ids out of
/// shape send nothing, and the `bobphone://compose` link opens the composer.
/// Pure — no pairing, no network.
@MainActor
final class IntentWriteTests: XCTestCase {

    private func snapshot(_ json: String) throws -> Snapshot {
        try JSONDecoder().decode(Snapshot.self, from: Data(json.utf8))
    }

    func testAnAnswerablePermissionCardCarriesTheAsksId() throws {
        let snap = try snapshot("""
        {"generated_at":1000,
         "agents":{"running":[{"session_id":"p1","nickname":"Cipher","project":"P","idle_seconds":5}]},
         "permissions":[{"request_id":"pr-1","session_id":"p1","tool_name":"Bash","description":"ls"}]}
        """)
        let card = try XCTUnwrap(NeedsYouActivityRule.subject(from: snap))
        XCTAssertEqual(card.kind, "permission")
        XCTAssertEqual(card.requestId, "pr-1")
        XCTAssertEqual(card.buttons, [.allow, .deny])
    }

    func testAnUnanswerablePermissionCardCarriesNoId() throws {
        let snap = try snapshot("""
        {"generated_at":1000,
         "agents":{"running":[{"session_id":"p1","nickname":"Cipher","project":"P","idle_seconds":5}]},
         "permissions":[{"request_id":"pr-1","session_id":"p1","tool_name":"Bash",
                         "description":"ls","answerable":false}]}
        """)
        let card = try XCTUnwrap(NeedsYouActivityRule.subject(from: snap))
        XCTAssertEqual(card.requestId, "")
        XCTAssertEqual(card.buttons, [])
    }

    func testAWaitingAgentOffersAcknowledgeAndTheIdChangesTheCard() {
        var a = NeedsYouAttributes.ContentState(kind: "permission", sessionId: "s1",
                                                requestId: "r1")
        var b = a
        XCTAssertTrue(NeedsYouActivityRule.same(a, b))
        b.requestId = "r2"
        XCTAssertFalse(NeedsYouActivityRule.same(a, b))
        a = .init(kind: "attention", sessionId: "s1")
        XCTAssertEqual(a.buttons, [.acknowledge])
    }

    func testAButtonIsExactlyTheBannersOneWrite() throws {
        let allow = try XCTUnwrap(IntentWrite.press(.allow, sessionId: "s1", requestId: "r1"))
        XCTAssertEqual(allow.action, PhoneActions.permissionVerdict)
        XCTAssertEqual(allow.fields, ["request_id": "r1", "behavior": "allow"])
        let deny = try XCTUnwrap(IntentWrite.press(.deny, sessionId: "s1", requestId: "r1"))
        XCTAssertEqual(deny.fields["behavior"], "deny")
        let ack = try XCTUnwrap(IntentWrite.press(.acknowledge, sessionId: "s1", requestId: ""))
        XCTAssertEqual(ack.action, PhoneActions.dismiss)
        XCTAssertEqual(ack.fields, ["session_id": "s1"])
        // The very press the banner's own action identifier makes.
        XCTAssertEqual(allow, LockScreenActions.press(
            actionIdentifier: LockScreenActions.allow,
            userInfo: ["act": "permission", "session_id": "s1", "request_id": "r1"]))
        XCTAssertEqual(ack, LockScreenActions.press(
            actionIdentifier: LockScreenActions.acknowledge,
            userInfo: ["act": "acknowledge", "session_id": "s1"]))
    }

    func testIdsOutOfShapeSendNothing() {
        XCTAssertNil(IntentWrite.press(.allow, sessionId: "s1", requestId: ""))
        XCTAssertNil(IntentWrite.press(.deny, sessionId: "s1", requestId: "a b"))
        XCTAssertNil(IntentWrite.press(.acknowledge, sessionId: "", requestId: ""))
        XCTAssertNil(IntentWrite.press(.acknowledge, sessionId: String(repeating: "x", count: 121),
                                       requestId: ""))
    }

    func testTheSharedVerbsAndIdRuleMatchTheApp() {
        XCTAssertEqual(NeedsYouButtons.permissionVerdictVerb, PhoneActions.permissionVerdict)
        XCTAssertEqual(NeedsYouButtons.dismissVerb, PhoneActions.dismiss)
        for id in ["", "ok", "a:b-c.d_e", "a b", "é", String(repeating: "x", count: 120),
                   String(repeating: "x", count: 121)] {
            XCTAssertEqual(NeedsYouButtons.idOK(id), LockScreenActions.idOK(id), id)
        }
    }

    func testALockedPhoneWritesNothing() async {
        XCTAssertFalse(IntentWrite.mayWrite(protectedDataAvailable: false))
        XCTAssertTrue(IntentWrite.mayWrite(protectedDataAvailable: true))
        let saved = IntentWrite.protectedDataAvailable
        let notify = IntentWrite.notify
        defer {
            IntentWrite.protectedDataAvailable = saved
            IntentWrite.notify = notify
        }
        IntentWrite.protectedDataAvailable = { false }
        IntentWrite.notify = { _, _, _ in }
        let sent = await IntentWrite.send(.allow, sessionId: "s1", requestId: "r1")
        XCTAssertFalse(sent, "fail closed: no protected data, no write")
    }

    func testOnlyAWriteThatLandedSettlesTheTile() {
        XCTAssertTrue(IntentWrite.landed(true))
        XCTAssertFalse(IntentWrite.landed(false))
        XCTAssertTrue(IntentWrite.landed(()), "a perform that answers nothing reads as landed")
    }

    func testTheComposeLinkOpensTheBoardComposerOnce() throws {
        let router = PhoneRouter(storageURL: FileManager.default.temporaryDirectory
            .appendingPathComponent("router-\(UUID().uuidString).json"),
                                 reader: { _ in throw CocoaError(.fileReadNoSuchFile) })
        router.open(FleetLinks.newCardURL)
        XCTAssertEqual(router.pendingTab, .board)
        XCTAssertFalse(router.takeCompose(for: .dashboard))
        XCTAssertTrue(router.takeCompose(for: .board))
        XCTAssertFalse(router.takeCompose(for: .board), "consumed on read")
        router.open(FleetLinks.needsYouURL)
        XCTAssertEqual(router.pendingTab, .dashboard)
        XCTAssertFalse(router.takeCompose(for: .board))
    }
}
