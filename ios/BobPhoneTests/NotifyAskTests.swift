import UserNotifications
import XCTest
@testable import BobPhone

/// The page before iOS asks: who sees it, and that nothing is asked before
/// the press. That a link waiting behind it still lands is a source rule
/// (`host/tests/test_phone_outside_app.py`).
@MainActor
final class NotifyAskTests: XCTestCase {

    private let record = PairingRecord(token: "t", host: "h", port: 1, deviceId: "d-1")

    private func registrar(_ status: UNAuthorizationStatus, asked: @escaping () -> Void = {}) -> PushRegistrar {
        let registrar = PushRegistrar()
        let suite = "notify-ask-\(UUID().uuidString)"
        registrar.defaults = UserDefaults(suiteName: suite)!
        registrar.readStatus = { status }
        registrar.authorize = { asked(); return true }
        registrar.registerRemote = {}
        return registrar
    }

    func testOnlyAnUndecidedPhoneSeesThePage() async {
        for (status, shows) in [(UNAuthorizationStatus.notDetermined, true), (.authorized, false),
                                (.denied, false), (.provisional, false)] {
            let registrar = registrar(status)
            await registrar.check(record: record)
            XCTAssertEqual(registrar.asksFirst(deviceId: record.deviceId), shows, "\(status.rawValue)")
        }
    }

    func testNotNowIsRememberedForThisPairingOnly() async {
        let registrar = registrar(.notDetermined)
        await registrar.check(record: record)
        registrar.notNow(deviceId: record.deviceId)
        XCTAssertFalse(registrar.asksFirst(deviceId: record.deviceId))
        XCTAssertTrue(registrar.asksFirst(deviceId: "d-2"))
        // Profile still offers the row that asks.
        XCTAssertTrue(registrar.undecided)
    }

    func testNothingIsAskedBeforeThePress() async {
        var asked = 0
        let registrar = registrar(.notDetermined) { asked += 1 }
        await registrar.check(record: record)
        XCTAssertEqual(asked, 0)
        XCTAssertFalse(registrar.requestingConsent)
        await registrar.askNow()
        XCTAssertEqual(asked, 1)
        XCTAssertFalse(registrar.requestingConsent)
        XCTAssertFalse(registrar.undecided)
    }
}
