import XCTest
@testable import BobPanel

/// Every way a pairing can end has an ending on screen, in whichever order
/// the facts arrive, and no code is held past its end.
@MainActor
final class PairingRuleTests: XCTestCase {

    private var asked: [Bool] = []
    private var answer = PairingResult(ok: false, detail: "")
    /// Taken in the test, never when the run starts: a code lives two real minutes.
    private lazy var start = Date().timeIntervalSince1970

    private func result(typed: Bool = false, code: String = "ABCDEFGH") -> PairingResult {
        PairingResult(ok: true, detail: "", code: code, host: "192.0.2.5",
                      hosts: ["192.0.2.5", "mac.local"], port: 19875,
                      expiresAt: start + 120, homeKey: "bWFkZSB1cA==", allowTyped: typed)
    }

    private func model() -> PairingModel {
        PairingModel { [unowned self] typed in
            asked.append(typed)
            return answer
        }
    }

    private func devices(_ ids: [String], open: Bool, name: String = "iPhone 17 Pro") -> Devices {
        var devices = Devices()
        devices.available = true
        devices.lanEnabled = true
        devices.pairingOpen = open
        devices.devices = ids.map { PairedDevice(id: $0, name: name) }
        return devices
    }

    private func settle() async {
        for _ in 0..<5 {
            await withCheckedContinuation { done in DispatchQueue.main.async { done.resume() } }
        }
    }

    func testANewPhoneIsNamedWhicheverFactComesFirst() {
        // The door shuts first, the phone comes a frame later.
        let late = model()
        late.open(result(), devices: devices(["old"], open: true))
        late.look(devices(["old"], open: false), now: start + 10)
        XCTAssertEqual(late.shown, .scan, "the phone may be a frame behind")
        late.look(devices(["old", "new"], open: false), now: start + 11)
        XCTAssertEqual(late.shown, .paired(id: "new", name: "iPhone 17 Pro"))
        XCTAssertEqual(PairingRule.title(late.shown), "Paired with iPhone 17 Pro")
        // The phone first.
        let early = model()
        early.open(result(), devices: devices(["old"], open: true))
        early.look(devices(["old", "new"], open: true), now: start + 10)
        early.look(devices(["old", "new"], open: false), now: start + 40)
        XCTAssertEqual(early.shown.outcome, "paired")
        // After the end was already said.
        let stopped = model()
        stopped.open(result(), devices: devices([], open: true))
        stopped.look(devices([], open: false), now: start + 10)
        stopped.look(devices([], open: false), now: start + 12)
        XCTAssertEqual(stopped.shown, .stopped)
        stopped.look(devices(["new"], open: false), now: start + 13)
        XCTAssertEqual(stopped.shown.outcome, "paired")
        let out = model()
        out.open(result(), devices: devices([], open: true))
        out.look(devices([], open: true), now: start + 120)
        XCTAssertEqual(out.shown, .ranOut)
        out.look(devices(["new"], open: false, name: ""), now: start + 121)
        XCTAssertEqual(PairingRule.title(out.shown), "Paired with a phone that gave no name")
    }

    func testARunOutCodeAndAStoppedOneAreToldApart() {
        let out = model()
        out.open(result(), devices: devices([], open: true))
        out.look(devices([], open: false), now: start + 120)
        XCTAssertEqual(out.shown, .ranOut)
        XCTAssertEqual(PairingRule.title(out.shown), "This code ran out")
        let stopped = model()
        stopped.open(result(), devices: devices([], open: true))
        stopped.look(devices([], open: false), now: start + 119)
        stopped.look(devices([], open: false), now: start + 122)
        XCTAssertEqual(stopped.shown, .stopped, "it was shut before its time was up")
        XCTAssertEqual(PairingRule.title(stopped.shown), "This code was stopped")
    }

    func testAStaleShutDoorRightAfterOpeningIsNotAnEnd() {
        let model = model()
        model.open(result(), devices: devices([], open: false))
        model.look(devices([], open: false), now: start + 5)
        XCTAssertEqual(model.shown, .scan)
        model.look(devices([], open: true), now: start + 6)
        model.look(devices([], open: false), now: start + 7)
        model.look(devices([], open: true), now: start + 8)
        model.look(devices([], open: true), now: start + 20)
        XCTAssertEqual(model.shown, .scan, "and it opened again")
    }

    func testNoCodeIsHeldPastItsEnd() {
        for end in [devices(["new"], open: true), devices([], open: true)] {
            let model = model()
            model.open(result(), devices: devices([], open: true))
            XCTAssertNotNil(model.session)
            model.look(end, now: start + 120)
            XCTAssertTrue(model.shown.ended)
            XCTAssertNil(model.session)
            var dumped = ""
            dump(model, to: &dumped)
            XCTAssertFalse(dumped.contains("ABCDEFGH"))
        }
        let closed = model()
        closed.open(result(), devices: devices([], open: true))
        closed.close()
        XCTAssertNil(closed.session)
        XCTAssertEqual(closed.shown.outcome, "closed")
        XCTAssertTrue(asked.isEmpty, "nothing but a press asks for a code")
    }

    func testANewCodeComesByAPressAndARefusalStandsInTheWindow() async {
        let model = model()
        model.open(result(), devices: devices(["old"], open: true))
        answer = result(typed: true, code: "JKLMNPQR")
        model.newCode(typed: true) { self.devices(["old"], open: true) }
        await settle()
        XCTAssertEqual(asked, [true])
        XCTAssertEqual(model.shown, .typed)
        XCTAssertEqual(model.codes, 2)
        XCTAssertTrue(model.typed)
        model.look(devices(["old"], open: true), now: start + 121)
        XCTAssertEqual(model.shown, .ranOut)
        answer = PairingResult(ok: false, detail: "Phone access is off")
        model.newCode(typed: false) { self.devices(["old"], open: false) }
        await settle()
        XCTAssertEqual(model.refused, "Phone access is off")
        XCTAssertEqual(model.shown, .ranOut)
        // One that got in on the last code is still the new one.
        answer = result()
        model.newCode(typed: false) { self.devices(["old", "new"], open: false) }
        await settle()
        XCTAssertEqual(model.shown.outcome, "paired")
    }

    func testAnAnswerAfterTheWindowWentShowsNothing() async {
        let model = model()
        model.open(result(), devices: devices([], open: true))
        answer = result()
        model.newCode(typed: false) { self.devices([], open: true) }
        model.close()
        await settle()
        XCTAssertNil(model.session)
    }

    func testTheCodeIsGroupedForReadingAlone() {
        XCTAssertEqual(PairingRule.grouped("ABCDEFGH"), "ABCD EFGH")
        XCTAssertEqual(PairingRule.grouped("482913"), "482 913")
        XCTAssertEqual(PairingRule.timeLeft(102), "1:42")
        let session = PairingSession(result: result(typed: true), knownIds: [])
        XCTAssertEqual(session.hostPort, "192.0.2.5:19875 +1 more")
        XCTAssertEqual(session.typedAddress, "192.0.2.5:19875")
    }
}
