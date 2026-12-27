import XCTest
@testable import BobPanel

/// Typed words in Settings: what each sheet sends, what it refuses, and that
/// nothing typed is lost by a refusal or kept after a close.
@MainActor
final class SettingsSheetsTests: XCTestCase {

    private var sent: [(action: String, value: Any?)] = []
    private var client: DaemonClient!
    private var state: SettingsWindowState!
    private var actions: SettingsActions!

    override func setUp() async throws {
        sent = []
        Panel.record = { [unowned self] action, value in sent.append((action, value)) }
        client = DaemonClient()
        client.snapshot.enrollment.available = true
        client.snapshot.enrollment.enrolled = [EnrolledProject(root: "/a/magpie", label: "magpie")]
        state = SettingsWindowState()
        actions = SettingsActions(client: client, state: state)
    }

    override func tearDown() async throws { Panel.record = nil }

    private func open(_ sheet: SettingsSheet) -> SettingsSheetForm {
        state.sheet = sheet
        return SettingsSheetForm(sheet, actions: actions)
    }

    /// The menu bar's next picture.
    private func hear(_ change: (inout DaemonClient.Settings) -> Void) async {
        change(&client.context.settings)
        await withCheckedContinuation { done in DispatchQueue.main.async { done.resume() } }
    }

    func testARowOpensItsSheetAndASecondPressDoesNothing() {
        actions.handleCustom(.routerModels(current: "a/b"))
        XCTAssertEqual(state.sheet, .routerModels(current: "a/b"))
        actions.handleCustom(.routerKey)
        XCTAssertEqual(state.sheet, .routerModels(current: "a/b"))
        XCTAssertEqual(state.escape(), .closedSheet)
        XCTAssertNil(state.sheet)
        XCTAssertNotEqual(state.escape(), .closedSheet)
        XCTAssertTrue(sent.isEmpty)
    }

    /// The row that opened it takes the keyboard back; the search box only
    /// when no row does.
    func testTheKeyboardGoesBackToTheRowThatOpenedTheSheet() {
        client.context.settings.launchAccountsEnabled = true
        actions.handleCustom(.addAccount)
        let row = state.sheetRow
        XCTAssertEqual(row, "custom:addAccount")
        let focus = state.focusRequest
        state.escape()
        XCTAssertFalse(state.takeReturn("custom:somethingElse"))
        XCTAssertTrue(state.takeReturn(row))
        state.returnToSearch()
        XCTAssertEqual(state.focusRequest, focus, "the row has it")
        actions.handleCustom(.addAccount)
        state.sheet = nil
        state.returnToSearch()
        XCTAssertEqual(state.focusRequest, focus + 1, "no row took it")
        actions.handleCustom(.addAccount)
        state.dropSheet()
        state.returnToSearch()
        XCTAssertEqual(state.focusRequest, focus + 1, "the window went")
    }

    func testAKeptAddressThatCannotWorkSaysSoAtOnce() {
        let form = open(.deployRemote(root: "/a/magpie", current: "two words"))
        XCTAssertEqual(form.problem, "A remote cannot hold spaces or control characters.")
        XCTAssertEqual(form.text, "two words")
    }

    func testAWrongDeployAddressKeepsTheWordsAndSaysWhy() {
        let form = open(.deployRemote(root: "/a/magpie", current: ""))
        form.text = "two words"
        form.act()
        XCTAssertEqual(form.problem, "A remote cannot hold spaces or control characters.")
        XCTAssertEqual(form.text, "two words")
        XCTAssertNotNil(state.sheet)
        XCTAssertTrue(sent.isEmpty)
        form.text = "origin"
        XCTAssertEqual(form.problem, "")
        form.act()
        XCTAssertEqual(sent.map(\.action), ["set_deploy_remote_root"])
        XCTAssertEqual(sent[0].value as? [String: String], ["root": "/a/magpie", "remote": "origin"])
        XCTAssertNil(state.sheet)
    }

    func testAPasswordInADeployAddressIsRefusedAndNeverDrawn() {
        let kept = "https://me:made-up@example.com/a.git"
        let form = open(.deployRemote(root: "/a/magpie", current: kept))
        XCTAssertEqual(form.text, "https://example.com/a.git")
        XCTAssertNotEqual(form.problem, "")
        form.text = kept
        form.act()
        XCTAssertNotEqual(form.problem, "")
        XCTAssertEqual(form.text, kept)
        XCTAssertTrue(sent.isEmpty)
        XCTAssertNil(DeployRemoteSetting.problem("https://example.com/@scope/a.git"))
        XCTAssertNil(DeployRemoteSetting.problem("git@example.com:me/a.git"))
        XCTAssertNil(DeployRemoteSetting.problem("ssh://git@example.com:22/me/a.git"))
        XCTAssertNotNil(DeployRemoteSetting.problem("ssh://me:made-up@example.com/a.git"))
        XCTAssertEqual(DeployRemoteSetting.shown("ssh://me:made-up@example.com/a.git"),
                       "ssh://me@example.com/a.git")
        XCTAssertNotNil(DeployRemoteSetting.problem("ssh://me@corp.com:made-up@host/x"))
        XCTAssertEqual(DeployRemoteSetting.shown("ssh://me@corp.com:made-up@host/x"),
                       "ssh://me@corp.com@host/x")
        var row = DeployRemoteSetting()
        row.remote = kept
        XCTAssertEqual(row.remoteLine, "Remote: https://example.com/a.git")
    }

    /// The menu bar drops a key or a name it cannot use without a word.
    func testAKeyOrANameTheRouterCannotUseStaysInTheSheet() {
        let form = open(.routerKey)
        for bad in ["short", "with a space in it", "zażółć-gęślą"] {
            form.text = bad
            form.act()
            XCTAssertNotEqual(form.problem, "", bad)
            XCTAssertEqual(form.text, bad)
        }
        form.close()
        let models = open(.routerModels(current: "a/b"))
        models.text = "a/b,\ntwo words"
        models.act()
        XCTAssertEqual(models.problem, "\"two words\" is not a model name. Write each one "
            + "exactly as the router shows it.")
        XCTAssertTrue(sent.isEmpty)
        XCTAssertNil(RouterWords.modelsProblem("a/b, openai/gpt-6:free\nqwen3@q4,"))
        XCTAssertNil(RouterWords.modelsProblem(""))
        XCTAssertNotNil(RouterWords.modelsProblem("a..b"))
        models.text = "a/b"
        models.act()
        XCTAssertEqual(sent.map(\.action), ["set_model_router_models"])
    }

    func testAnUnenrolledProjectSendsNothing() {
        let form = open(.deployRemote(root: "/a/magpie", current: "origin"))
        client.snapshot.enrollment.enrolled = []
        form.act()
        XCTAssertEqual(form.problem, SettingsSheetForm.projectGone)
        XCTAssertTrue(sent.isEmpty)
    }

    func testTheKeyIsNeverGivenBackAndGoesOnEveryClose() {
        let form = open(.routerKey)
        XCTAssertEqual(form.text, "")
        XCTAssertFalse(form.canAct)
        form.text = "typed-in-a-test"
        XCTAssertFalse(String(describing: form).contains("typed-in-a-test"))
        form.close()
        XCTAssertEqual(form.text, "")
        XCTAssertTrue(sent.isEmpty)
        let again = open(.routerKey)
        again.text = "typed-in-a-test"
        again.act()
        XCTAssertEqual(sent.map(\.action), ["set_model_router_key"])
        XCTAssertEqual(again.text, "")
        XCTAssertNil(state.sheet)
    }

    func testAnAccountWaitsForItsAnswer() async {
        let form = open(.account)
        form.text = "  "
        XCTAssertFalse(form.canAct)
        form.text = "Work"
        form.act()
        XCTAssertTrue(form.busy)
        XCTAssertFalse(form.canAct)
        XCTAssertEqual(sent[0].value as? [String: String], ["label": "Work"])
        await hear { $0.accountBusy = ["new"] }
        XCTAssertNotNil(state.sheet, "not done before the answer")
        await hear {
            $0.accountBusy = []
            $0.accountError = "that is not a folder"
        }
        XCTAssertEqual(form.problem, "That is not a folder")
        XCTAssertEqual(form.text, "Work")
        form.act()
        await hear {
            $0.accountError = ""
            $0.launchAccounts = [DaemonClient.LaunchAccount(
                id: "w", label: "Work", configDir: "~/.claude-work", status: "current",
                statusWords: "", seen: false, ready: false)]
        }
        XCTAssertNil(state.sheet)
    }

    func testAnAccountNobodyAnswersCanBeTriedAgain() async {
        let form = open(.account)
        form.text = "Work"
        form.limit = 0
        form.act()
        for _ in 0..<200 where form.busy { try? await Task.sleep(nanoseconds: 10_000_000) }
        XCTAssertEqual(form.problem, SettingsSheetForm.noAnswer)
        XCTAssertTrue(form.canAct)
        XCTAssertEqual(form.text, "Work")
    }
}
