import XCTest
@testable import BobPanel

/// One question before every press that cannot be taken back. Driven through
/// `SettingsActions` with a never-started client: what would be sent is
/// caught at `Panel.send` and at the shared URL session.
@MainActor
final class SettingsAskTests: XCTestCase {

    private var sent: [String] = []
    private var client: DaemonClient!
    private var state: SettingsWindowState!
    private var actions: SettingsActions!
    /// Its own per test: a named pasteboard is shared by the whole Mac, and a
    /// sibling test process clearing it empties this one mid-test.
    private let board = NSPasteboard.withUniqueName()

    override func setUp() async throws {
        sent = []
        SettingsAskSpy.bodies = []
        XCTAssertTrue(URLProtocol.registerClass(SettingsAskSpy.self))
        Panel.record = { [unowned self] action, _ in sent.append(action) }
        client = DaemonClient()
        state = SettingsWindowState()
        actions = SettingsActions(client: client, state: state)
        actions.clipboard = board
        seed()
    }

    override func tearDown() async throws {
        Panel.record = nil
        URLProtocol.unregisterClass(SettingsAskSpy.self)
        PanelAnalytics.client = nil
        board.releaseGlobally()
    }

    private func seed() {
        var raw: [String: Any] = [
            "launch_accounts_enabled": true,
            "account_handoff_enabled": true,
            "launch_accounts": [["id": "work", "label": "Work",
                                 "config_dir": "~/.claude-work"]],
            "agent_pack": ["available": true,
                           "projects": [["root": "/Users/me/proj", "profile": "mac",
                                         "last_result": "ok"]]],
            "settings_restore": ["available": true, "readable": true, "same": false,
                                 "prev_keys": 41, "current_keys": 3, "stamp": "s1",
                                 "consent_back": ["analytics"], "note": ""],
        ]
        raw["version"] = "1.0.0"
        var context = DaemonClient.PanelContext()
        context.settings = DaemonClient.Settings(raw, base: DaemonClient.Settings())
        context.deskToken = "desk"
        client.context = context
        var snapshot = Snapshot()
        snapshot.enrollment = SettingsInventories.enrolledOne()
        snapshot.devices = SettingsInventories.pairedEverything()
        client.snapshot = snapshot
        var report = ScratchSpaceReport()
        report.available = true
        report.freeableBytes = 4_200_000_000
        report.freeableCount = 3
        state.scratchSpace = report
    }

    private let asked: [(SettingsRow.CustomAction, String, String)] = [
        (.unpair(deviceId: "abc"), "custom:unpair:abc", "Un-pair Kitchen?"),
        (.awayOff(deviceId: "abc"), "custom:away-off:abc", "End away access for Kitchen now?"),
        (.unenrol(root: "/Users/me/proj"), "custom:unenrol:/Users/me/proj", "Un-enrol proj?"),
        (.installPack(root: "/Users/me/proj", profile: "mac"),
         "custom:installPack:/Users/me/proj",
         "Install the agent pack for Mac app in proj?"),
        (.stopPackSync(root: "/Users/me/proj"), "custom:stopPackSync:/Users/me/proj",
         "Stop updating the agent pack in proj?"),
        (.removeAccount(id: "work"), "custom:removeAccount:work", "Remove Work?"),
        (.accountHandoffNow, "custom:accountHandoffNow", "Hand off running sessions now?"),
        (.freeScratch, "custom:freeScratch", "Free 4.2 GB?"),
        (.restoreSettings(stamp: "s1"), SettingsMenuModel.restoreRowId,
         "Put back 41 settings and restart?"),
        (.copyDeskToken, SettingsMenuModel.deskTokenRowId, "Copy the desk key?"),
        (.killSwitch, SettingsMenuModel.killRowId, "Stop everything now?"),
    ]

    private func rowId(_ action: SettingsRow.CustomAction) -> String? {
        SettingsMenuModel.flattened(actions.rows()).first {
            if case .custom(let other) = $0.kind { return other == action }
            return false
        }?.id
    }

    private var daemonWrites: [String] {
        SettingsAskSpy.bodies.filter { $0 != "track_event" }
    }

    private func settle() { RunLoop.main.run(until: Date().addingTimeInterval(0.3)) }

    func testElevenPressesAskAndSendNothing() throws {
        XCTAssertEqual(asked.count, 11)
        for (action, _, title) in asked {
            let id = try XCTUnwrap(rowId(action), "no row for \(action)")
            state.ask = nil
            actions.handleCustom(action)
            XCTAssertEqual(state.ask?.title, title)
            XCTAssertEqual(state.ask?.rowId, id)
            XCTAssertFalse(state.ask?.act.isEmpty ?? true)
            XCTAssertFalse(state.ask?.keep.isEmpty ?? true)
            XCTAssertFalse(state.ask?.detail.isEmpty ?? true)
        }
        settle()
        XCTAssertEqual(sent, [])
        XCTAssertEqual(daemonWrites, [])
    }

    func testTickedKindsSendNothingUntilTheOneInstallAnswer() throws {
        var values: [[String: String]] = []
        Panel.record = { [unowned self] action, value in
            sent.append(action)
            if let value = value as? [String: String] { values.append(value) }
        }
        client.context.settings.agentPack.projects = []
        let web = "custom:packKind:/Users/me/proj:web"
        let mac = "custom:packKind:/Users/me/proj:mac"
        XCTAssertTrue(actions.pressRow(id: web, wanted: true))
        XCTAssertTrue(actions.pressRow(id: web, wanted: true))
        XCTAssertTrue(actions.pressRow(id: mac, wanted: true))
        XCTAssertEqual(sent, [])
        let install = "custom:installPack:/Users/me/proj"
        XCTAssertTrue(actions.pressRow(id: install, wanted: nil))
        XCTAssertEqual(state.ask?.title,
                       "Install the agent pack for Web and Mac app in proj?")
        // A tick changed under an open question closes it.
        XCTAssertTrue(actions.pressRow(id: web, wanted: false))
        XCTAssertNil(state.ask)
        XCTAssertTrue(actions.pressRow(id: web, wanted: true))
        XCTAssertTrue(actions.pressRow(id: install, wanted: nil))
        XCTAssertTrue(actions.pressRow(id: install, wanted: nil))
        XCTAssertEqual(sent, ["install_agent_pack"])
        XCTAssertEqual(values, [["root": "/Users/me/proj", "profile": "web+mac"]])
        // A refused mix says to untick one of them, so they are still ticked.
        XCTAssertEqual(state.packTicks["/Users/me/proj"], ["web", "mac"])
        // Ticks not installed go with the window.
        let controller = SettingsWindowController(client: client)
        controller.actions.handleCustom(.packKind(root: "/Users/me/proj", kind: "web"))
        XCTAssertFalse(controller.state.packTicks.isEmpty)
        controller.forceClose()
        XCTAssertTrue(controller.state.packTicks.isEmpty)
    }

    func testNoOtherActionAsks() {
        for action: SettingsRow.CustomAction in [
            .enrolFolder, .pairDevice, .relayAddress(openLive: false), .addAccount, .measureScratch,
            .accessLog, .newLook, .designSystem, .awayDays(deviceId: "abc", days: 7),
        ] {
            XCTAssertFalse(SettingsAsks.asks(action), "\(action)")
        }
    }

    func testTheUnenrolQuestionUsesTheSidebarsSentence() throws {
        actions.handleCustom(.unenrol(root: "/Users/me/proj"))
        XCTAssertEqual(state.ask?.detail,
                       "Dark Army stops watching this project and it leaves the list. "
                        + "Its cards stay on the board; enrol it again from + or Settings.")
    }

    func testTheActSendsOnceAndTheKeepSendsNothing() throws {
        actions.handleCustom(.killSwitch)
        actions.keepAsk()
        XCTAssertNil(state.ask)
        XCTAssertEqual(sent, [])

        actions.handleCustom(.killSwitch)
        let ask = try XCTUnwrap(state.ask)
        actions.answerAsk(ask)
        XCTAssertNil(state.ask)
        XCTAssertEqual(sent, ["kill_all"])
    }

    func testEachActSendsTodaysMessage() throws {
        for (action, expected): (SettingsRow.CustomAction, String) in [
            (.installPack(root: "/Users/me/proj", profile: "mac"), "install_agent_pack"),
            (.stopPackSync(root: "/Users/me/proj"), "stop_agent_pack_sync"),
            (.removeAccount(id: "work"), "remove_launch_account"),
            (.accountHandoffNow, "account_handoff_now"),
            (.restoreSettings(stamp: "s1"), "restore_preferences"),
        ] {
            sent = []
            actions.handleCustom(action)
            actions.answerAsk(try XCTUnwrap(state.ask))
            XCTAssertEqual(sent, [expected])
        }
        actions.handleCustom(.copyDeskToken)
        XCTAssertNil(board.string(forType: .string))
        actions.answerAsk(try XCTUnwrap(state.ask))
        XCTAssertEqual(board.string(forType: .string), "desk")
    }

    func testEveryWayOfClosingSendsNothing() throws {
        let closes: [(String, () -> Void)] = [
            ("section", { self.state.section = .devices }),
            ("page", { self.state.page = SettingsHomes.designSystemRowId }),
            ("search", { self.state.query = "a" }),
            ("escape", { self.state.escape() }),
            ("facts", {
                self.client.snapshot = Snapshot()
                self.actions.reconcileAsk()
            }),
        ]
        for (name, close) in closes {
            seed()
            state.section = .general
            state.page = nil
            state.query = ""
            actions.handleCustom(.unpair(deviceId: "abc"))
            XCTAssertNotNil(state.ask, name)
            close()
            XCTAssertNil(state.ask, name)
        }
        XCTAssertEqual(sent, [])
        XCTAssertEqual(daemonWrites, [])
    }

    func testAnOpenProjectThatIsGoneGoesBackToTheList() {
        let page = SettingsProjectsPage.page(root: "/Users/me/proj")
        state.section = .projects
        state.page = page
        actions.handleCustom(.unenrol(root: "/Users/me/proj"))
        actions.reconcilePage()
        XCTAssertEqual(state.page, page)
        XCTAssertNotNil(state.ask)
        client.snapshot = Snapshot()
        actions.reconcilePage()
        XCTAssertNil(state.page)
        XCTAssertNil(state.ask)
        // A page that is no project's is left alone.
        state.page = SettingsHomes.designSystemRowId
        actions.reconcilePage()
        XCTAssertEqual(state.page, SettingsHomes.designSystemRowId)
    }

    func testAQuestionWhoseFactsMovedDoesNotAct() throws {
        actions.handleCustom(.unpair(deviceId: "abc"))
        let ask = try XCTUnwrap(state.ask)
        client.snapshot = Snapshot()
        actions.answerAsk(ask)
        settle()
        XCTAssertNil(state.ask)
        XCTAssertEqual(daemonWrites, [])
    }

    func testAPressRowAsksThenASecondPressOfTheSameRowActs() {
        XCTAssertTrue(actions.pressRow(id: SettingsMenuModel.killRowId, wanted: nil))
        XCTAssertNotNil(state.ask)
        XCTAssertEqual(sent, [])
        XCTAssertTrue(actions.pressRow(id: SettingsMenuModel.killRowId, wanted: nil))
        XCTAssertNil(state.ask)
        XCTAssertEqual(sent, ["kill_all"])
    }

    func testAPressOfADifferentRowStartsOver() throws {
        let pack = try XCTUnwrap(rowId(.stopPackSync(root: "/Users/me/proj")))
        XCTAssertTrue(actions.pressRow(id: SettingsMenuModel.killRowId, wanted: nil))
        XCTAssertTrue(actions.pressRow(id: pack, wanted: nil))
        XCTAssertEqual(state.ask?.rowId, pack)
        XCTAssertEqual(sent, [])
    }

    func testTheHandOffNeverPressesRestoreDeskKeyOrTheTwoSwitches() {
        for id in [SettingsMenuModel.restoreRowId, SettingsMenuModel.deskTokenRowId,
                   "toggle:set_chief_rebuilds", "toggle:set_fast_track",
                   "toggle:set_factory_fixes", "toggle:set_deploy_repairs"] {
            XCTAssertFalse(actions.pressRow(id: id, wanted: true), id)
        }
        XCTAssertNil(state.ask)
        XCTAssertEqual(sent, [])
    }

    func testTheAnswerIsCountedOnceAsWords() throws {
        PanelAnalytics.client = client
        actions.handleCustom(.killSwitch)
        actions.answerAsk(try XCTUnwrap(state.ask))
        actions.handleCustom(.killSwitch)
        actions.dismissedAsk(try XCTUnwrap(state.ask))
        for _ in 0..<20 where SettingsAskSpy.answers.count < 2 { settle() }
        XCTAssertEqual(SettingsAskSpy.answers.sorted(),
                       ["stop_everything/act", "stop_everything/keep"])
    }

    func testNoTitleInAnyStateAsksForASecondPress() {
        for (action, _, _) in asked { actions.handleCustom(action) }
        for row in SettingsMenuModel.flattened(actions.rows()) {
            XCTAssertNil(row.title.range(of: "press again|really\\?", options: [
                .regularExpression, .caseInsensitive]), row.title)
        }
    }
}

/// Answers every request this process makes with an empty success and keeps
/// the action names, so no test can reach a running Dark Army.
private final class SettingsAskSpy: URLProtocol {
    static var bodies: [String] = []
    static var answers: [String] = []

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        var data = request.httpBody ?? Data()
        if let stream = request.httpBodyStream {
            stream.open()
            var buffer = [UInt8](repeating: 0, count: 4096)
            while case let read = stream.read(&buffer, maxLength: buffer.count), read > 0 {
                data.append(buffer, count: read)
            }
            stream.close()
        }
        let body = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
        let action = body["action"] as? String ?? request.url?.path ?? ""
        DispatchQueue.main.sync {
            Self.bodies.append(action)
            if body["event"] as? String == "settings_question_answered",
               let props = body["props"] as? [String: Any] {
                Self.answers.append("\(props["question"] ?? "")/\(props["answer"] ?? "")")
            }
        }
        let response = HTTPURLResponse(url: request.url!, statusCode: 200,
                                       httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data("{\"ok\":true}".utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
