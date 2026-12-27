import XCTest
@testable import BobPanel

/// The refused tries, the answers to their alerts, and the sheet that says
/// where this Mac is reached from away. No daemon: every call is a stand-in.
@MainActor
final class SettingsSecurityTests: XCTestCase {

    private var section = SecuritySection(available: true,
                                          alerts: [AccessAlert(id: "a"), AccessAlert(id: "b")])
    private var acked: [String] = []
    private var ackAnswer = ActionResult(ok: true, detail: "")
    private var report: AccessLogReport?

    private func log(seconds: Double = 60) -> SettingsAccessLog {
        let log = SettingsAccessLog(presses: LookPresses(seconds: seconds, count: { _ in }))
        log.live = { [unowned self] in section }
        log.fetch = { [unowned self] in report }
        log.ack = { [unowned self] id in
            acked.append(id)
            return ackAnswer
        }
        return log
    }

    private func settle() async {
        for _ in 0..<8 {
            await withCheckedContinuation { done in DispatchQueue.main.async { done.resume() } }
        }
    }

    private func entries(_ count: Int) throws -> AccessLogReport {
        let rows = (0..<count).map {
            #"{"id": "e\#($0)", "ts": \#(1000 + $0), "door": "lan", "peer": "192.0.2.9", "text": "refused"}"#
        }.joined(separator: ",")
        return try JSONDecoder().decode(AccessLogReport.self, from: Data(
            #"{"available": true, "generated_at": 2000, "entries": [\#(rows)]}"#.utf8))
    }

    // MARK: That was me

    func testAnAnswerWaitsAndCanBeTakenBack() async {
        let log = log()
        log.thatWasMe("a")
        XCTAssertTrue(log.isHeld("a"))
        XCTAssertFalse(log.isHeld("b"))
        log.presses.undo()
        await settle()
        XCTAssertTrue(acked.isEmpty)
    }

    /// Hiding the window and quitting send what is held (`flush`), once.
    func testHidingInsideTheFiveSecondsSendsItOnce() async {
        let log = log()
        log.thatWasMe("a")
        log.presses.flush()
        log.presses.flush()
        await settle()
        XCTAssertEqual(acked, ["a"])
        XCTAssertEqual(log.telling, ["a"], "it stays until the daemon's list drops it")
        section.alerts.removeFirst()
        log.settle()
        XCTAssertTrue(log.telling.isEmpty)
    }

    func testTwoAlertsNeverShareAPress() async {
        let log = log()
        log.thatWasMe("a")
        log.thatWasMe("b")
        await settle()
        XCTAssertEqual(acked, ["a"], "the first goes as the second is held")
        XCTAssertTrue(log.isHeld("b"))
    }

    func testARefusedAnswerStandsOnItsAlert() async {
        ackAnswer = ActionResult(ok: false, detail: "that alert is not open")
        let log = log()
        log.thatWasMe("a")
        log.presses.flush()
        await settle()
        XCTAssertEqual(log.refusals, ["a": "that alert is not open"])
        XCTAssertTrue(log.telling.isEmpty)
        log.thatWasMe("a")
        XCTAssertTrue(log.refusals.isEmpty)
    }

    func testAnAlertGoneMeanwhileSendsNothing() async {
        let log = log()
        log.thatWasMe("a")
        section.alerts = [AccessAlert(id: "b")]
        log.presses.flush()
        await settle()
        XCTAssertTrue(acked.isEmpty)
    }

    // MARK: The list

    func testTheListsFiveStates() async throws {
        let log = log()
        XCTAssertEqual(log.list, .loading)
        await log.load()
        XCTAssertEqual(log.list, .failed)
        report = AccessLogReport()
        await log.load()
        XCTAssertEqual(log.list, .unreported)
        report = try entries(0)
        await log.load()
        XCTAssertEqual(log.list, .nothing)
        report = try entries(3)
        await log.load()
        XCTAssertEqual(log.list, .rows)
        report = nil
        await log.load()
        XCTAssertEqual(log.list, .rows, "an older list stays")
        XCTAssertTrue(log.failed)
        XCTAssertTrue(SettingsAccessLog.older(try XCTUnwrap(log.report))
            .hasPrefix("This list is from "))
    }

    func testTheCutAndTheAlertsLeftOutAreSaid() throws {
        XCTAssertNil(SettingsAccessLog.cut(499))
        XCTAssertEqual(SettingsAccessLog.cut(500), "Showing the newest 500.")
        XCTAssertNil(SettingsAccessLog.more(0))
        XCTAssertEqual(SettingsAccessLog.more(3), "and 3 more")
        func hidden(_ json: String) throws -> Int {
            try JSONDecoder().decode(SecuritySection.self, from: Data(json.utf8)).hidden
        }
        XCTAssertEqual(try hidden(#"{"available": true, "alerts": [], "hidden": 3}"#), 3)
        XCTAssertEqual(try hidden(#"{"available": true, "alerts": []}"#), 0)
    }

    func testATryNamesItsPhoneAndIsCopiedWhole() throws {
        let phone = PairedDevice(id: "abc", name: "Kitchen")
        XCTAssertEqual(SettingsAccessLog.device("abc", devices: [phone]), "Kitchen")
        XCTAssertEqual(SettingsAccessLog.device("gone", devices: [phone]),
                       "A phone that is no longer paired")
        XCTAssertEqual(SettingsAccessLog.device("", devices: [phone]), "Unknown device")
        var entry = try entries(1).entries[0]
        entry.deviceId = "abc"
        let line = try XCTUnwrap(SettingsAccessLog.lines([entry], devices: [phone]).first)
        for part in ["Wi-Fi", "Kitchen", "refused", "192.0.2.9", "abc"] {
            XCTAssertTrue(line.copy.contains(part), part)
        }
        XCTAssertEqual(line.source, "abc")
        entry.deviceId = ""
        XCTAssertEqual(SettingsAccessLog.lines([entry], devices: []).first?.source,
                       "address:192.0.2.9")
    }

    /// A picture's client asks nobody for the real list.
    func testAClientNeverStartedReadsNothing() async {
        let actions = SettingsActions(client: DaemonClient(), state: SettingsWindowState())
        await actions.accessLog.load()
        XCTAssertNil(actions.accessLog.report)
        XCTAssertTrue(actions.accessLog.failed)
    }

    // MARK: The relay sheet

    private var saved: [[String]] = []
    private var onRelay: () -> Void = {}
    private var relayAnswer = ActionResult(ok: true, detail: "")
    private var liveAnswer = ActionResult(ok: true, detail: "")

    private func form(state given: SettingsWindowState? = nil,
                      change: (inout Devices) -> Void = { _ in }) -> RelayForm {
        let state = given ?? SettingsWindowState()
        var devices = Devices()
        devices.relayURL = "https://relay.example"
        devices.relayWSURL = "wss://live.example"
        devices.pushSecretStated = true
        devices.pushSecretSet = true
        change(&devices)
        state.sheet = .relay(openLive: false)
        return RelayForm(openLive: false, devices: devices, state: state, calls: .init(
            relay: { [unowned self] in
                saved.append(["relay", $0, $1])
                onRelay()
                return relayAnswer
            },
            live: { [unowned self] in saved.append(["live", $0]); return liveAnswer }))
    }

    func testTheSheetSavesTheAddressThenTheLiveLink() async {
        let state = SettingsWindowState()
        let form = form(state: state)
        XCTAssertEqual(form.password, "", "never given back")
        form.address = " https://new.example "
        form.password = " made up "
        form.save()
        form.save()
        await settle()
        XCTAssertEqual(saved, [["relay", "https://new.example", "made up"],
                               ["live", "wss://live.example"]])
        XCTAssertNil(state.sheet)
        XCTAssertEqual(form.password, "")
    }

    func testARefusedAddressKeepsTheWordsAndSavesNoLiveLink() async {
        relayAnswer = ActionResult(ok: false, detail: "that is not an https address")
        let state = SettingsWindowState()
        let form = form(state: state)
        form.address = "http://plain"
        form.password = "made up"
        form.save()
        await settle()
        XCTAssertEqual(form.addressProblem, "that is not an https address")
        XCTAssertEqual(form.address, "http://plain")
        XCTAssertEqual(form.password, "made up")
        XCTAssertEqual(saved.count, 1)
        XCTAssertNotNil(state.sheet)
        form.address = "https://plain"
        XCTAssertEqual(form.addressProblem, "")
        form.close()
        XCTAssertEqual(form.password, "")
        XCTAssertNil(state.sheet)
    }

    func testARefusedLiveLinkSaysTheFirstWasSaved() async {
        liveAnswer = ActionResult(ok: false, detail: "that is not a wss address")
        let form = form()
        form.save()
        await settle()
        XCTAssertTrue(form.liveOpen)
        XCTAssertEqual(form.note, RelayForm.halfSaved)
        XCTAssertEqual(form.liveProblem, "that is not a wss address")
        XCTAssertFalse(form.busy)
    }

    func testTheSheetSaysWhatSavingWouldDo() {
        let form = form { $0.devices = [PairedDevice(id: "abc", name: "Kitchen")] }
        XCTAssertEqual(form.addressHint, "It begins with https://.")
        form.address = "https://other.example"
        XCTAssertEqual(form.addressHint, "Pair your phone again at home after you change this.")
        form.address = ""
        XCTAssertEqual(form.addressHint,
                       "Saving this empty turns the relay off and removes its password.")
        XCTAssertTrue(self.form { $0.pushSecretSet = false }.passwordHint
            .hasPrefix("No password stored."))
        let refused = self.form {
            $0.relayHealth.stated = true
            $0.relayHealth.state = "failing"
            $0.relayHealth.status = 401
        }
        XCTAssertEqual(refused.passwordProblem, RelayForm.passwordRefused)
    }

    /// The words are taken at the press: a sheet closed right after Save, or
    /// between the two calls, still sends what was typed and never an empty
    /// address, which would turn the relay off for every phone.
    func testASheetThatWentDuringASaveStillSendsWhatWasTyped() async {
        for between in [false, true] {
            saved = []
            let state = SettingsWindowState()
            let form = form(state: state)
            if between {
                onRelay = { form.close() }
            }
            form.address = "https://new.example"
            form.password = "made up"
            form.save()
            if !between { form.close() }
            await settle()
            onRelay = {}
            XCTAssertEqual(saved, [["relay", "https://new.example", "made up"],
                                   ["live", "wss://live.example"]])
            XCTAssertEqual(form.address, "")
            XCTAssertEqual(form.password, "")
            XCTAssertTrue(state.refusals.isEmpty)
        }
    }

    func testARefusalAfterTheSheetWentStandsUnderAwayFromHome() async {
        relayAnswer = ActionResult(ok: false, detail: "that is not an https address")
        let state = SettingsWindowState()
        let first = form(state: state)
        first.save()
        first.close()
        await settle()
        XCTAssertEqual(saved.count, 1)
        XCTAssertEqual(state.refusals[RelayForm.rowId],
                       "Not saved: that is not an https address")
        relayAnswer = ActionResult(ok: true, detail: "")
        liveAnswer = ActionResult(ok: false, detail: "that is not a wss address")
        let second = form(state: state)
        second.save()
        second.close()
        await settle()
        XCTAssertEqual(state.refusals[RelayForm.rowId],
                       "The relay address is saved. The live link is not: that is not a wss address")
    }

    func testNoAnswerNeverSaysTheAddressWasNotSaved() async {
        relayAnswer = ActionResult(ok: false, detail: "").plainly
        let form = form()
        form.save()
        await settle()
        XCTAssertEqual(form.addressProblem, RelayForm.maybeSaved)
        XCTAssertEqual(form.address, "https://relay.example")
    }
}
