import XCTest
@testable import BobPanel

/// The first-run checklist's whole contract, at the seams: the per-root
/// progress table, the once-per-opening decision, the same-root rule, the
/// remembered completion, the launch line's wording and the denied-only
/// notification warning. Nothing here draws a view.
final class FirstRunChecklistTests: XCTestCase {

    // MARK: - fixtures

    private func snapshot(_ json: String) throws -> Snapshot {
        try JSONDecoder().decode(Snapshot.self, from: Data(json.utf8))
    }

    /// A frame with `enrollment` stated. `roots` is the ledger; `facts` the
    /// daemon's per-root observations; `checklist: false` omits the block
    /// entirely, as an older daemon would.
    private func frame(at clock: Double = 100, roots: [String],
                       facts: [(String, Bool)] = [],
                       own: Set<String> = [],
                       checklist: Bool = true) throws -> Snapshot {
        let enrolled = roots.map { #"{"root": "\#($0)", "label": "\#(($0 as NSString).lastPathComponent)"}"# }
            .joined(separator: ",")
        // `own` roots carry `"own_checkout": true`; every other fact omits
        // the key, as an older daemon would.
        var rows: [String] = []
        var factRoots: Set<String> = []
        for fact in facts {
            factRoots.insert(fact.0)
            let mark: String = own.contains(fact.0) ? #", "own_checkout": true"# : ""
            rows.append(#"{"root": "\#(fact.0)", "session_observed": \#(fact.1)\#(mark)}"#)
        }
        for root in own.subtracting(factRoots).sorted() {
            rows.append(#"{"root": "\#(root)", "session_observed": false, "own_checkout": true}"#)
        }
        let observed = rows.joined(separator: ",")
        let block = checklist ? #", "checklist": {"available": true, "roots": [\#(observed)]}"# : ""
        return try snapshot("""
        {"generated_at": \(clock), "enrollment": {"available": true,
         "enrolled": [\(enrolled)], "pending": [], "other": 0\(block)}}
        """)
    }

    private func states(_ progress: FirstRunChecklist.Progress) -> [FirstRunChecklist.StepState] {
        progress.steps.map(\.state)
    }

    // MARK: - progress

    func testTheTwoStepsHaveExactlyTheseTitles() throws {
        let snap = try frame(roots: ["/p/a"])
        let progress = FirstRunChecklist.progress(root: "/p/a", enrollment: snap.enrollment)
        XCTAssertEqual(progress.steps.map(\.title), ["Add a project folder", "Start an assistant"])
        XCTAssertEqual(FirstRunChecklist.titles.count, 2)
    }

    func testProgressTableAllCombinations() throws {
        typealias S = FirstRunChecklist.StepState
        let cases: [(enrolled: Bool, session: Bool, expect: [S], note: String)] = [
            (false, false, [.current, .next], "nothing yet"),
            (true, false, [.done, .current], "enrolled only"),
            (true, true, [.done, .done], "both"),
            // Facts for a root that is not enrolled are no evidence at all.
            (false, true, [.current, .next], "unenrolled root's facts"),
        ]
        for c in cases {
            let snap = try frame(roots: c.enrolled ? ["/p/a"] : [],
                                 facts: [("/p/a", c.session)])
            let progress = FirstRunChecklist.progress(root: "/p/a", enrollment: snap.enrollment)
            XCTAssertEqual(states(progress), c.expect, c.note)
            // Exactly one current step before completion, none after.
            let current = progress.steps.filter { $0.state == .current }.count
            XCTAssertEqual(current, progress.complete ? 0 : 1, c.note)
        }
    }

    /// An older daemon still sends `editor_observed`; it decodes and means nothing.
    func testALegacyEditorObservedKeyIsIgnored() throws {
        let snap = try snapshot(#"""
        {"generated_at": 100, "enrollment": {"available": true,
         "enrolled": [{"root": "/p/a", "label": "a"}], "pending": [], "other": 0,
         "checklist": {"available": true,
           "roots": [{"root": "/p/a", "editor_observed": true, "session_observed": false}]}}}
        """#)
        XCTAssertEqual(states(FirstRunChecklist.progress(root: "/p/a", enrollment: snap.enrollment)),
                       [.done, .current])
    }

    func testANilRootIsTwoUnstartedSteps() throws {
        let snap = try frame(roots: [])
        let progress = FirstRunChecklist.progress(root: nil, enrollment: snap.enrollment)
        XCTAssertEqual(states(progress), [.current, .next])
        XCTAssertNil(progress.root)
    }

    func testMissingFactsForAnEnrolledRootLeaveLaterStepsUnticked() throws {
        // Enrolled, but the daemon has published no facts row for it yet.
        let snap = try frame(roots: ["/p/a"], facts: [])
        XCTAssertEqual(states(FirstRunChecklist.progress(root: "/p/a", enrollment: snap.enrollment)),
                       [.done, .current])
    }

    func testNoStepFromRootAMayCombineWithRootB() throws {
        let snap = try frame(roots: ["/p/a", "/p/b"],
                             facts: [("/p/a", false), ("/p/b", true)])
        XCTAssertEqual(states(FirstRunChecklist.progress(root: "/p/a", enrollment: snap.enrollment)),
                       [.done, .current])
        XCTAssertEqual(states(FirstRunChecklist.progress(root: "/p/b", enrollment: snap.enrollment)),
                       [.done, .done])
    }

    func testAccessibleLabelsCarryTheStateWord() {
        let step = FirstRunChecklist.Step(id: 1, title: "Start a session", state: .current)
        XCTAssertEqual(step.accessibleLabel, "Current step: Start a session")
        XCTAssertEqual(FirstRunChecklist.StepState.done.rawValue, "Done")
        XCTAssertEqual(FirstRunChecklist.StepState.next.rawValue, "Next")
    }

    func testInstructionsNameTheFolderAndThePrivateKey() {
        let enrol = FirstRunChecklist.Step(id: 0, title: "", state: .current)
        let start = FirstRunChecklist.Step(id: 1, title: "", state: .current)
        XCTAssertTrue(FirstRunChecklist.instruction(for: enrol, folderLabel: "x").contains("private key"))
        XCTAssertTrue(FirstRunChecklist.instruction(for: start, folderLabel: "acme").contains("acme"))
        let startInstruction = FirstRunChecklist.instruction(for: start, folderLabel: "acme")
        XCTAssertTrue(startInstruction.contains("Claude Code"))
        XCTAssertTrue(startInstruction.contains("Codex"))
        XCTAssertTrue(startInstruction.contains("Grok"))
        XCTAssertFalse(FirstRunChecklist.instruction(for: start, folderLabel: "acme").contains("prompt first"))
    }

    // MARK: - root selection

    func testSelectRootKeepsTheFollowedRootWhileEnrolledAndSortsOtherwise() {
        XCTAssertEqual(FirstRunChecklist.selectRoot(previous: nil, enrolled: ["/z", "/a"]), "/a")
        XCTAssertEqual(FirstRunChecklist.selectRoot(previous: "/z", enrolled: ["/z", "/a"]), "/z")
        // Removal invalidates and chooses again, deterministically.
        XCTAssertEqual(FirstRunChecklist.selectRoot(previous: "/z", enrolled: ["/m", "/a"]), "/a")
        XCTAssertNil(FirstRunChecklist.selectRoot(previous: "/z", enrolled: []))
    }

    // MARK: - the decision

    func testDecisionTable() throws {
        // No checklist block: an older daemon, ordinary UI.
        XCTAssertEqual(FirstRunChecklist.decide(
            enrollment: try frame(roots: [], checklist: false).enrollment, completed: false),
            .unsupported)
        // No enrolment section at all.
        XCTAssertEqual(FirstRunChecklist.decide(enrollment: Enrollment(), completed: false),
                       .unsupported)
        XCTAssertEqual(FirstRunChecklist.decide(
            enrollment: try frame(roots: []).enrollment, completed: true), .alreadyDone)
        XCTAssertEqual(FirstRunChecklist.decide(
            enrollment: try frame(roots: ["/p/a"], facts: [("/p/a", true)]).enrollment,
            completed: false), .skipAndComplete)
        XCTAssertEqual(FirstRunChecklist.decide(
            enrollment: try frame(roots: ["/p/a"], facts: [("/p/a", false)]).enrollment,
            completed: false), .show)
        XCTAssertEqual(FirstRunChecklist.decide(
            enrollment: try frame(roots: []).enrollment, completed: false), .show)
        // A session in Dark Army's own checkout does not skip a newcomer's setup.
        XCTAssertEqual(FirstRunChecklist.decide(
            enrollment: try frame(roots: ["/src/da"], facts: [("/src/da", true)],
                                  own: ["/src/da"]).enrollment,
            completed: false), .show)
    }

    // MARK: - the opening

    func testTheDefaultOpeningShowsTheChecklistOnTheFirstAuthoritativeSnapshot() throws {
        var opening = FirstRunChecklist.Opening()
        // A blank snapshot (nothing decoded yet) decides nothing.
        XCTAssertFalse(opening.advance(snapshot: Snapshot(), completed: false))
        XCTAssertFalse(opening.decided)
        XCTAssertFalse(opening.advance(snapshot: try frame(roots: []), completed: false))
        XCTAssertEqual(opening.placement, .checklist)
        XCTAssertNil(opening.selectedRoot)
    }

    func testASessionAlreadyPresentOnTheFirstSnapshotSkipsAndPersists() throws {
        var opening = FirstRunChecklist.Opening()
        let persist = opening.advance(
            snapshot: try frame(roots: ["/p/a"], facts: [("/p/a", true)]),
            completed: false)
        XCTAssertTrue(persist)
        XCTAssertEqual(opening.placement, .none)
    }

    func testASessionArrivingAfterTheChecklistAppearedCompletesItInPlace() throws {
        var opening = FirstRunChecklist.Opening()
        opening.advance(snapshot: try frame(roots: ["/p/a"]), completed: false)
        XCTAssertEqual(opening.placement, .checklist)
        XCTAssertEqual(opening.selectedRoot, "/p/a")
        opening.advance(snapshot: try frame(at: 110, roots: ["/p/a"],
                                            facts: [("/p/a", false)]),
                        completed: false)
        XCTAssertEqual(opening.placement, .checklist)
        let persist = opening.advance(
            snapshot: try frame(at: 120, roots: ["/p/a"], facts: [("/p/a", true)]),
            completed: false)
        XCTAssertTrue(persist)
        XCTAssertEqual(opening.placement, .completed)
        // A later quiet frame keeps the all-ticked display for this opening.
        XCTAssertFalse(opening.advance(snapshot: try frame(at: 130, roots: ["/p/a"]),
                                       completed: true))
        XCTAssertEqual(opening.placement, .completed)
        // The next opening, with completion remembered, is ordinary.
        opening.reset()
        XCTAssertFalse(opening.advance(snapshot: try frame(at: 140, roots: ["/p/a"]),
                                       completed: true))
        XCTAssertEqual(opening.placement, .none)
    }

    func testTheCheckedRootFollowsThePickerAndSurvivesUntilUnenrolled() throws {
        var opening = FirstRunChecklist.Opening()
        opening.advance(snapshot: try frame(roots: ["/p/b", "/p/a"]), completed: false)
        XCTAssertEqual(opening.selectedRoot, "/p/a")            // canonical sort
        opening.choose(root: "/p/b")
        opening.advance(snapshot: try frame(at: 110, roots: ["/p/b", "/p/a"],
                                            facts: [("/p/a", true)]),
                        completed: false)
        // Root A's ticks do not complete a checklist following root B.
        XCTAssertEqual(opening.selectedRoot, "/p/b")
        XCTAssertEqual(opening.placement, .checklist)
        // B leaves the ledger: the choice is invalidated and A is chosen again.
        opening.advance(snapshot: try frame(at: 120, roots: ["/p/a"],
                                            facts: [("/p/a", false)]),
                        completed: false)
        XCTAssertEqual(opening.selectedRoot, "/p/a")
    }

    func testALegacyDaemonAndACompletedInstallLeaveTheOrdinaryUI() throws {
        var opening = FirstRunChecklist.Opening()
        opening.advance(snapshot: try frame(roots: [], checklist: false), completed: false)
        XCTAssertEqual(opening.placement, .none)
        XCTAssertTrue(opening.decided)
        var done = FirstRunChecklist.Opening()
        done.advance(snapshot: try frame(roots: []), completed: true)
        XCTAssertEqual(done.placement, .none)
    }

    func testChoosingIsIgnoredOnceComplete() throws {
        var opening = FirstRunChecklist.Opening()
        opening.advance(snapshot: try frame(roots: ["/p/a"]), completed: false)
        opening.advance(snapshot: try frame(at: 110, roots: ["/p/a", "/p/b"],
                                            facts: [("/p/a", true)]),
                        completed: false)
        XCTAssertEqual(opening.placement, .completed)
        opening.choose(root: "/p/b")
        XCTAssertEqual(opening.selectedRoot, "/p/a")
    }

    /// The newcomer's own flow: checklist showing → a terminal covers the panel
    /// (occlusion, **not** an opening boundary) → session started → back. Even if something did end the opening in between,
    /// the re-decision must resume the checklist and complete it — never
    /// find the session and skip the tutorial.
    func testAShownChecklistIsStickyAcrossAReDecisionAndCompletesNotSkips() throws {
        var opening = FirstRunChecklist.Opening()
        opening.advance(snapshot: try frame(roots: ["/p/a"]), completed: false)
        XCTAssertEqual(opening.placement, .checklist)
        opening.reset()
        XCTAssertFalse(opening.decided)
        XCTAssertTrue(opening.resumeChecklist)
        let persist = opening.advance(
            snapshot: try frame(at: 110, roots: ["/p/a"], facts: [("/p/a", true)]),
            completed: false)
        XCTAssertEqual(opening.placement, .completed)
        XCTAssertTrue(persist)
        XCTAssertFalse(opening.resumeChecklist)
        // The same first snapshot on a fresh, never-shown opening skips.
        var fresh = FirstRunChecklist.Opening()
        fresh.advance(snapshot: try frame(at: 110, roots: ["/p/a"], facts: [("/p/a", true)]),
                      completed: false)
        XCTAssertEqual(fresh.placement, .none)
    }

    /// With several folders, the one the reader picked follows the sticky
    /// checklist across a put-away; a resumed checklist that re-picked the
    /// first root by sort would show step 2 waiting on the wrong folder.
    func testAStickyChecklistKeepsTheFolderItFollowed() throws {
        var opening = FirstRunChecklist.Opening()
        opening.advance(snapshot: try frame(roots: ["/p/a", "/p/b"]), completed: false)
        opening.choose(root: "/p/b")
        opening.reset()
        XCTAssertEqual(opening.selectedRoot, "/p/b")
        let persist = opening.advance(
            snapshot: try frame(at: 110, roots: ["/p/a", "/p/b"],
                                facts: [("/p/b", true)]),
            completed: false)
        XCTAssertEqual(opening.selectedRoot, "/p/b")
        XCTAssertEqual(opening.placement, .completed)
        XCTAssertTrue(persist)
        // A followed root that left the ledger is dropped, not kept.
        var gone = FirstRunChecklist.Opening()
        gone.advance(snapshot: try frame(roots: ["/p/a", "/p/b"]), completed: false)
        gone.choose(root: "/p/b")
        gone.reset()
        gone.advance(snapshot: try frame(at: 110, roots: ["/p/a"]), completed: false)
        XCTAssertEqual(gone.selectedRoot, "/p/a")
        // A finished checklist carries nothing over.
        opening.reset()
        XCTAssertNil(opening.selectedRoot)
    }

    func testStickinessSurvivesRepeatedResetsAndEndsWithCompletion() throws {
        var opening = FirstRunChecklist.Opening()
        opening.advance(snapshot: try frame(roots: []), completed: false)
        opening.reset()
        opening.reset()
        XCTAssertTrue(opening.resumeChecklist)
        // Still unfinished on the next opening: resumed, not re-decided.
        opening.advance(snapshot: try frame(at: 110, roots: ["/p/a"]), completed: false)
        XCTAssertEqual(opening.placement, .checklist)
        // Completed: the following opening is ordinary and nothing sticks.
        opening.advance(snapshot: try frame(at: 120, roots: ["/p/a"],
                                            facts: [("/p/a", true)]),
                        completed: false)
        XCTAssertEqual(opening.placement, .completed)
        opening.reset()
        XCTAssertFalse(opening.resumeChecklist)
        opening.advance(snapshot: try frame(at: 130, roots: ["/p/a"]), completed: true)
        XCTAssertEqual(opening.placement, .none)
    }

    /// The opening's boundary is the put-away path's own counter, stepped by
    /// `hide()` and `windowWillClose` and by nothing else — not `shown`,
    /// which a status-item click on an occluded panel also steps.
    @MainActor
    func testTheOpeningEndsOnTheHiddenCounterNotOnShownOrOcclusion() {
        let router = FocusRouter()
        XCTAssertEqual(router.hidden, 0)
        router.noteShown()
        XCTAssertEqual(router.hidden, 0, "a deliberate show is not a put-away")
        router.noteHidden()
        XCTAssertEqual(router.hidden, 1)
        XCTAssertEqual(router.shown, 1)
    }

    // MARK: - persistence

    private var originalRoot: URL!
    private var tempRoot: URL!

    override func setUpWithError() throws {
        originalRoot = PanelPlacement.root
        tempRoot = FileManager.default.temporaryDirectory
            .appendingPathComponent("bob-checklist-tests-\(UUID().uuidString)",
                                    isDirectory: true)
        try FileManager.default.createDirectory(at: tempRoot,
                                                withIntermediateDirectories: true)
        PanelPlacement.root = tempRoot
    }

    override func tearDownWithError() throws {
        PanelPlacement.root = originalRoot
        try? FileManager.default.removeItem(at: tempRoot)
    }

    private func writeRaw(_ body: [String: Any]) throws {
        try JSONSerialization.data(withJSONObject: body).write(to: PanelPlacement.path)
    }

    private func readRaw() throws -> [String: Any] {
        try XCTUnwrap(try JSONSerialization.jsonObject(
            with: try Data(contentsOf: PanelPlacement.path)) as? [String: Any])
    }

    func testCompletionDefaultsFalseAndRoundTrips() throws {
        // An agent asks first only for somebody who has never opened it: a
        // set-up install counts as having opened them all.
        // A Mac already set up has visited all; a newcomer shown the list
        // has visited none, even once they complete it; a record stands.
        XCTAssertEqual(FirstVisit.settled(saved: nil, listShown: false,
                                          completed: true),
                       FirstVisit.places.map(\.rawValue))
        XCTAssertEqual(FirstVisit.settled(saved: nil, listShown: true,
                                          completed: false), [])
        XCTAssertNil(FirstVisit.settled(saved: nil, listShown: false,
                                        completed: false))
        XCTAssertNil(FirstVisit.settled(saved: [], listShown: false,
                                        completed: true))
        XCTAssertTrue(FirstVisit.asks(.chief, visited: [], opened: []))
        XCTAssertFalse(FirstVisit.asks(.chief, visited: ["chief"], opened: []))
        XCTAssertFalse(FirstVisit.asks(.chief, visited: [], opened: ["chief"]))
        XCTAssertFalse(FirstVisit.asks(.leads, visited: [], opened: []))
        XCTAssertTrue(FirstVisit.talkMayStart(saved: nil, read: true, opened: []))
        XCTAssertTrue(FirstVisit.talkMayStart(saved: [], read: false, opened: []))
        XCTAssertFalse(FirstVisit.talkMayStart(saved: [], read: true, opened: []))
        XCTAssertFalse(PanelPlacement.checklistCompleted())
        PanelPlacement.saveChecklistCompleted(true)
        XCTAssertTrue(PanelPlacement.checklistCompleted())
        XCTAssertEqual(try readRaw()[PanelPlacement.checklistCompletedKey] as? Bool, true)
        PanelPlacement.saveChecklistCompleted(false)
        XCTAssertFalse(PanelPlacement.checklistCompleted())
    }

    func testCompletionWritePreservesFramesBoardKeysAndUnknownKeys() throws {
        try writeRaw(["frames": ["1": [1, 2, 300, 400]],
                      "board_projects": ["a"],
                      "board_row_flips": ["done"],
                      "left": 12,
                      "from_the_future": ["x": 1]])
        PanelPlacement.saveChecklistCompleted(true)
        let body = try readRaw()
        XCTAssertEqual(body["board_projects"] as? [String], ["a"])
        XCTAssertEqual(body["board_row_flips"] as? [String], ["done"])
        XCTAssertEqual(body["left"] as? Int, 12)
        XCTAssertNotNil(body["from_the_future"])
        XCTAssertNotNil(body["frames"])
        XCTAssertEqual(PanelPlacement.frame(for: 1)?.width, 300)
        XCTAssertEqual(PanelPlacement.boardProjects(), ["a"])
    }

    func testMalformedAndFutureCompletionValuesDecodeFalse() throws {
        for value: Any in ["yes", 1, ["done": true], NSNull()] {
            try writeRaw([PanelPlacement.checklistCompletedKey: value])
            XCTAssertFalse(PanelPlacement.checklistCompleted(), "\(value)")
        }
    }

    func testOtherWritersKeepTheCompletionKey() throws {
        PanelPlacement.saveChecklistCompleted(true)
        PanelPlacement.saveBoardProjects(["p"])
        PanelPlacement.saveBoardColumnFlips(["done"])
        PanelPlacement.saveFrame(NSRect(x: 0, y: 0, width: 500, height: 500), for: 7)
        XCTAssertTrue(PanelPlacement.checklistCompleted())
    }

    // MARK: - the launch line

    private func report(_ hooks: String, _ login: String,
                        detail: String = "") -> DaemonClient.LaunchReport {
        DaemonClient.LaunchReport(
            hooks: .init(status: hooks, detail: detail),
            loginItem: .init(status: login, detail: detail))
    }

    func testLaunchLineNamesBothAndNeverClaimsAnAttempt() {
        XCTAssertEqual(
            FirstRunChecklist.launchLine(report("unchanged", "changed")),
            "This launch: Claude Code connection in place; start at login turned on.")
        XCTAssertEqual(
            FirstRunChecklist.launchLine(report("pending", "pending")),
            "This launch: Claude Code connection checking…; start at login checking….")
        XCTAssertEqual(
            FirstRunChecklist.launchLine(report("changed", "unchanged")),
            "This launch: Claude Code connection set up; start at login unchanged.")
        XCTAssertEqual(
            FirstRunChecklist.launchLine(report("unknown", "unknown")),
            "This launch: Claude Code connection unknown; start at login unknown.")
    }

    func testALoginItemWaitingForTheNextLoginNeverSaysEnabled() {
        var r = report("unchanged", "unchanged")
        r.loginItem = .init(status: "changed",
                            detail: "login item updated, effective at the next login")
        XCTAssertEqual(
            FirstRunChecklist.launchLine(r),
            "This launch: Claude Code connection in place; "
                + "login item updated, effective at the next login.")
        r.loginItem = .init(status: "changed", detail: "login item enabled")
        XCTAssertTrue(FirstRunChecklist.launchLine(r).hasSuffix("start at login turned on."))
    }

    func testAFailureOutranksTheSuccessWordingAndCarriesItsDetail() {
        var r = report("unchanged", "unchanged")
        r.loginItem = .init(status: "failed",
                            detail: "login item written but launchd did not register it")
        let line = FirstRunChecklist.launchLine(r)
        XCTAssertTrue(line.hasPrefix("This launch had a problem: "))
        XCTAssertTrue(line.contains("start at login failed — login item written but launchd did not register it"))
        XCTAssertFalse(line.contains("start at login turned on"))
    }

    func testAnUnknownStatusWordDecodesAsUnknownNotSuccess() {
        let outcome = DaemonClient.LaunchOutcome(["status": "succeeded"],
                                                 base: .init())
        XCTAssertEqual(outcome.status, "unknown")
        let settings = DaemonClient.Settings(
            ["launch": ["hooks": ["status": "changed", "detail": "hooks installed"]]],
            base: DaemonClient.Settings())
        XCTAssertEqual(settings.launch.hooks.status, "changed")
        XCTAssertEqual(settings.launch.loginItem.status, "pending")
        XCTAssertTrue(settings.launch.anyPending)
    }

    func testAPendingResultUpdatesInPlaceThroughTheContext() {
        var settings = DaemonClient.Settings(
            ["launch": ["login_item": ["status": "pending"]]], base: DaemonClient.Settings())
        XCTAssertTrue(FirstRunChecklist.launchLine(settings.launch).contains("start at login checking…"))
        settings = DaemonClient.Settings(
            ["launch": ["login_item": ["status": "changed", "detail": "login item enabled"]]],
            base: settings)
        XCTAssertTrue(FirstRunChecklist.launchLine(settings.launch).contains("start at login turned on"))
        // An older daemon's extension block is ignored, and an absent block
        // keeps what was held.
        settings = DaemonClient.Settings(["launch": ["extension": ["status": "failed"]]], base: settings)
        XCTAssertFalse(settings.launch.anyFailed)
        settings = DaemonClient.Settings([:], base: settings)
        XCTAssertEqual(settings.launch.loginItem.status, "changed")
    }

    // MARK: - notifications

    func testOnlyAnExplicitDenialDrawsTheWarning() {
        XCTAssertTrue(FirstRunChecklist.notificationsDenied("denied"))
        for other in ["authorized", "not_determined", "unavailable", "error", "unknown", ""] {
            XCTAssertFalse(FirstRunChecklist.notificationsDenied(other), other)
        }
        XCTAssertEqual(FirstRunChecklist.deniedLine, "Notifications are off for Dark Army")
    }

    func testNotificationStatusRidesTheContextAndDefaultsUnknown() {
        // The setup rows ride the same push: drawn only when a problem.
        let rows = DaemonClient.Settings(["setup_rows": [
            ["id": "claude_code", "state": "problem", "title": "Claude Code was not found"],
            ["id": "apple_tools", "state": "ok", "title": ""]]],
            base: DaemonClient.Settings())
        XCTAssertEqual(SetupRow.problems(rows.setupRows).map(\.id), ["claude_code"])
        XCTAssertEqual(DaemonClient.Settings([:], base: rows).setupRows, rows.setupRows)
        XCTAssertEqual(DaemonClient.Settings().notificationStatus, "unknown")
        let denied = DaemonClient.Settings(["notification_status": "denied"],
                                           base: DaemonClient.Settings())
        XCTAssertEqual(denied.notificationStatus, "denied")
        // Allowing and returning: the next context clears it, no relaunch.
        let allowed = DaemonClient.Settings(["notification_status": "authorized"], base: denied)
        XCTAssertFalse(FirstRunChecklist.notificationsDenied(allowed.notificationStatus))
    }

    // MARK: - Dark Army's own checkout, own terminal, and the next step

    func testOwnCheckoutDecodesAbsentAsFalseAndPresentAsGiven() throws {
        let snap = try frame(roots: ["/p/a", "/src/dark-army"],
                             facts: [("/p/a", false)], own: ["/src/dark-army"])
        let checklist = try XCTUnwrap(snap.enrollment.checklist)
        XCTAssertEqual(checklist.facts(for: "/p/a")?.ownCheckout, false)
        XCTAssertEqual(checklist.facts(for: "/src/dark-army")?.ownCheckout, true)
        XCTAssertEqual(checklist.ownCheckoutRoots, ["/src/dark-army"])
        // What enrolling said beyond "done", and a Claude that has said
        // nothing, both reach the window.
        XCTAssertEqual(SettingsActions.enrolNote("a is enrolled — no first commit made"),
                       "no first commit made")
        XCTAssertEqual(SettingsActions.enrolNote("a is already enrolled"), "")
        XCTAssertEqual(SettingsActions.enrolNote(
            "a is enrolled — git started — first commit made — "
                + "default setup script and merge check written"), "")
        let told = try JSONDecoder().decode(Enrollment.self, from: Data(
            #"{"quiet": [{"id": "launch:1", "project": "acme", "card_id": "c"}]}"#.utf8))
        XCTAssertEqual(told.quiet.map(\.id), ["launch:1"])
        XCTAssertEqual(told.quiet.first?.subject, "acme")
        let explicit = try JSONDecoder().decode(ChecklistRootFacts.self, from: Data(
            #"{"root": "/p/b", "own_checkout": false}"#.utf8))
        XCTAssertFalse(explicit.ownCheckout)
    }

    func testCandidatesDropTheOwnCheckoutAndKeepTheRestSorted() throws {
        let snap = try frame(roots: ["/p/zed", "/src/dark-army", "/p/acme"],
                             own: ["/src/dark-army"])
        XCTAssertEqual(FirstRunChecklist.candidates(enrollment: snap.enrollment).map(\.root),
                       ["/p/acme", "/p/zed"])
        // No facts block at all (an older daemon): nothing is marked, so
        // nothing is dropped.
        let old = try frame(roots: ["/p/b", "/p/a"], checklist: false)
        XCTAssertEqual(FirstRunChecklist.candidates(enrollment: old.enrollment).map(\.root),
                       ["/p/a", "/p/b"])
    }

    func testTheCheckoutAloneLeavesStepOneCurrent() throws {
        var opening = FirstRunChecklist.Opening()
        let snap = try frame(roots: ["/src/dark-army"], own: ["/src/dark-army"])
        XCTAssertFalse(opening.advance(snapshot: snap, completed: false))
        XCTAssertEqual(opening.placement, .checklist)
        XCTAssertNil(opening.selectedRoot)
        XCTAssertEqual(states(FirstRunChecklist.progress(root: opening.selectedRoot,
                                                         enrollment: snap.enrollment)),
                       [.current, .next])
    }

    func testANewcomersFolderBesideTheCheckoutIsTheOneFollowed() throws {
        var opening = FirstRunChecklist.Opening()
        // "/a" sorts before the checkout's root: it would have been picked
        // by the old rule had it been the checkout, and "/z" after.
        let snap = try frame(roots: ["/a/dark-army", "/z/mine"], own: ["/a/dark-army"])
        opening.advance(snapshot: snap, completed: false)
        XCTAssertEqual(opening.selectedRoot, "/z/mine")
        XCTAssertEqual(FirstRunChecklist.selectRoot(
            previous: nil,
            enrolled: FirstRunChecklist.candidates(enrollment: snap.enrollment).map(\.root)),
            "/z/mine")
        // A followed root that turns out to be the checkout is dropped.
        var followed = FirstRunChecklist.Opening()
        followed.advance(snapshot: try frame(roots: ["/a/dark-army"]), completed: false)
        XCTAssertEqual(followed.selectedRoot, "/a/dark-army")
        followed.advance(snapshot: snap, completed: false)
        XCTAssertEqual(followed.selectedRoot, "/z/mine")
    }

    func testStepTwoNamesOnlyTheTerminalRoute() {
        let start = FirstRunChecklist.Step(id: 1, title: "", state: .current)
        let terminal = FirstRunChecklist.instruction(for: start, folderLabel: "acme")
        XCTAssertTrue(terminal.contains("in a terminal inside acme"))
        XCTAssertTrue(terminal.contains("installed and signed in once"))
        XCTAssertFalse(terminal.contains("VS Code"))
        XCTAssertFalse(terminal.contains("board"))
        XCTAssertFalse(terminal.contains("START"))
    }

    private func boardProject(_ name: String, _ root: String) throws -> BoardProject {
        try JSONDecoder().decode(BoardProject.self, from: Data(
            #"{"name": "\#(name)", "root": "\#(root)"}"#.utf8))
    }

    func testTheFirstCardIsFiledOnlyWhereTheBoardOffersTheFolder() throws {
        let offered = [try boardProject("Acme App", "/p/acme"), try boardProject("zed", "/p/zed")]
        XCTAssertEqual(FirstRunChecklist.firstCardFiling(selectedRoot: "/p/acme",
                                                         boardProjects: offered),
                       .init(project: "Acme App", root: "/p/acme"))
        // No live session there: the board does not list the
        // folder, so the composer opens blank rather than pre-filled with a
        // root `board_create` would refuse.
        XCTAssertEqual(FirstRunChecklist.firstCardFiling(selectedRoot: "/p/mine",
                                                         boardProjects: offered),
                       .init(project: "", root: ""))
        XCTAssertEqual(FirstRunChecklist.firstCardFiling(selectedRoot: nil,
                                                         boardProjects: offered),
                       .init(project: "", root: ""))
        XCTAssertEqual(FirstRunChecklist.firstCardFiling(selectedRoot: "",
                                                         boardProjects: [try boardProject("", "")]),
                       .init(project: "", root: ""))
    }

    func testSetupCompleteNamesTheFirstCard() {
        XCTAssertTrue(FirstRunChecklist.completeLine.contains("write your first card"))
        XCTAssertTrue(FirstRunChecklist.completeLine.contains("press Start"))
        XCTAssertEqual(FirstRunChecklist.firstCardAction, "Write your first card")
    }

    func testTheWelcomeHasFiveStepsAndCompletionStaysTwo() {
        let progress = FirstRunChecklist.progress(root: nil, enrollment: Enrollment())
        XCTAssertEqual(progress.steps.count, 2)
        let fresh = FirstRunChecklist.welcomeSteps(progress: progress, hooks: "changed",
                                                   hasCard: false, paired: false)
        XCTAssertEqual(fresh.map(\.title), ["Connected to Claude Code",
                                            "Add a project folder", "Start an assistant",
                                            "Write your first card", "Pair an iPhone (optional)"])
        XCTAssertEqual(fresh.map(\.state), [.done, .current, .next, .next, .next])
        let failed = FirstRunChecklist.welcomeSteps(progress: progress, hooks: "failed",
                                                    hasCard: false, paired: true)
        XCTAssertEqual(failed.map(\.state), [.current, .next, .next, .next, .done])
    }
}
