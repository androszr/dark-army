import ActivityKit
import XCTest
@testable import BobPhone

/// `NeedsYouActivityRule` over literal snapshots: which decision is the live
/// card, what it says, and what step follows from the card already up.
/// Pure — no ActivityKit, no controller.
@MainActor
final class LiveActivityRuleTests: XCTestCase {

    private func snapshot(_ json: String) throws -> Snapshot {
        try JSONDecoder().decode(Snapshot.self, from: Data(json.utf8))
    }

    private func state(_ kind: String = "attention", nickname: String = "Vex",
                       slug: String = "vex", work: String = "", since: Double = 100,
                       sessionId: String = "s1", working: Int? = nil, needsYou: Int? = nil,
                       standingBy: Int? = nil, costUsd: Double? = nil,
                       tokensK: Int? = nil) -> NeedsYouAttributes.ContentState {
        NeedsYouAttributes.ContentState(nickname: nickname, slug: slug, kind: kind,
                                        work: work, since: since, sessionId: sessionId,
                                        working: working, needsYou: needsYou,
                                        standingBy: standingBy, costUsd: costUsd,
                                        tokensK: tokensK)
    }

    // MARK: - the subject

    func testTheSubjectIsTheFirstSessionItemAndCardsAreSkipped() throws {
        // Two card entries rank above the waiting row (`look` before
        // `stopped`) and neither carries a face: the session is the card.
        let snap = try snapshot("""
        {
          "generated_at": 1000,
          "agents": {"waiting": [
            {"session_id":"w1","nickname":"Vex","project":"P","idle_seconds":40}
          ]},
          "board": {"cards": [
            {"id":"e1","title":"Ended","project":"P","needs_you":true},
            {"id":"m1","title":"Manual","project":"P",
             "manual_check_due":true,"manual_steps":"look"}
          ]}
        }
        """)
        XCTAssertEqual(snap.decisionItems.map(\.target.key), ["c:e1", "c:m1", "s:w1"])
        let subject = try XCTUnwrap(NeedsYouActivityRule.subject(from: snap))
        XCTAssertEqual(subject.sessionId, "w1")
        XCTAssertEqual(subject.kind, "attention")
        XCTAssertEqual(subject.nickname, "Vex")
        XCTAssertEqual(subject.slug, "vex")
        XCTAssertEqual(subject.since, 960)
    }

    func testAPromptOutranksAQuestionOutranksAWaitingRow() throws {
        let snap = try snapshot("""
        {
          "generated_at": 1000,
          "agents": {
            "running": [{"session_id":"p1","nickname":"Cipher","project":"P","idle_seconds":5}],
            "waiting": [
              {"session_id":"w1","nickname":"Vex","project":"P","idle_seconds":900},
              {"session_id":"q1","nickname":"Mira","project":"P","idle_seconds":9,
               "questions":[{"text":"ok?"}]}
            ]
          },
          "permissions": [
            {"request_id":"pr","session_id":"p1","tool_name":"Bash","description":"ls"}
          ]
        }
        """)
        XCTAssertEqual(NeedsYouActivityRule.subject(from: snap)?.sessionId, "p1")
        XCTAssertEqual(NeedsYouActivityRule.subject(from: snap)?.kind, "permission")

        let noPrompt = try snapshot("""
        {
          "generated_at": 1000,
          "agents": {"waiting": [
            {"session_id":"w1","nickname":"Vex","project":"P","idle_seconds":900},
            {"session_id":"q1","nickname":"Mira","project":"P","idle_seconds":9,
             "questions":[{"text":"ok?"}]}
          ]}
        }
        """)
        let subject = try XCTUnwrap(NeedsYouActivityRule.subject(from: noPrompt))
        XCTAssertEqual(subject.sessionId, "q1")
        XCTAssertEqual(subject.kind, "question")
    }

    func testAnAcknowledgedItemIsNotASubject() throws {
        let snap = try snapshot("""
        {
          "generated_at": 1000,
          "agents": {"waiting": [
            {"session_id":"w1","nickname":"Vex","project":"P","idle_seconds":40}
          ]},
          "inbox": {"available": true, "acks": [
            {"key":"s:w1","kind":"waiting","fp":"waiting"}
          ]}
        }
        """)
        XCTAssertTrue(snap.decisionItems.isEmpty)
        XCTAssertNil(NeedsYouActivityRule.subject(from: snap))
    }

    func testAnEmptyListHasNoSubject() throws {
        XCTAssertNil(NeedsYouActivityRule.subject(from: try snapshot("{}")))
        let running = try snapshot("""
        {"agents": {"running": [{"session_id":"r1","nickname":"Vex","project":"P"}]}}
        """)
        XCTAssertNil(NeedsYouActivityRule.subject(from: running))
    }

    func testAnOrphanPermissionWithNoRowIsNotASubject() throws {
        // A published prompt with no agent row is a read-only inbox entry;
        // with no row there is no face and no clock, so no card.
        let snap = try snapshot("""
        {
          "permissions": [
            {"request_id":"pr","session_id":"ghost","tool_name":"Bash","description":"ls"}
          ]
        }
        """)
        XCTAssertEqual(snap.decisionItems.count, 1)
        XCTAssertNil(NeedsYouActivityRule.subject(from: snap))
    }

    func testAPermissionSubjectCarriesTheToolClassFromTheNameAlone() throws {
        // UI audit B3: the Mac's `live_activity.tool_class`, restated — the
        // card the app starts says what the Mac's first update will say.
        let snap = try snapshot("""
        {
          "agents": {"running": [{"session_id":"p1","nickname":"Cipher","project":"P"}]},
          "permissions": [
            {"request_id":"r1","session_id":"p1","tool_name":"Bash",
             "description":"Delete the build folder","input_preview":"rm -rf build"}
          ]
        }
        """)
        let subject = try XCTUnwrap(NeedsYouActivityRule.subject(from: snap))
        XCTAssertEqual(subject.kind, "permission")
        XCTAssertEqual(subject.toolClass, "bash")
        XCTAssertEqual(subject.askLine, "wants to run a command")
        XCTAssertFalse(subject.askLine.contains("rm -rf"))
        XCTAssertFalse(NeedsYouActivityRule.same(
            subject, { var other = subject; other.toolClass = "edit"; return other }()))
        XCTAssertEqual(NeedsYouAttributes.ToolClass.of(toolName: "mcp__github__x"), "mcp")
        XCTAssertEqual(NeedsYouAttributes.ToolClass.of(toolName: "Frobnicate"), "other")
        XCTAssertEqual(NeedsYouAttributes.ToolClass.of(toolName: ""), "other")
    }

    // MARK: - the work line

    func testWorkIsTheBoundCardsTitleElseTheDaemonsCardLineElseTheName() throws {
        let bound = try snapshot("""
        {
          "agents": {"waiting": [
            {"session_id":"w1","nickname":"Vex","name":"the row's name","project":"P","idle_seconds":4}
          ]},
          "board": {"cards": [
            {"id":"c1","title":"  Rename   the strip ","project":"P","session_id":"w1","link_state":"live"}
          ]}
        }
        """)
        XCTAssertEqual(NeedsYouActivityRule.subject(from: bound)?.work, "Rename the strip")

        let refined = try snapshot("""
        {
          "agents": {"waiting": [
            {"session_id":"w1","nickname":"Vex","name":"the row's name","project":"P","idle_seconds":4}
          ]},
          "board": {"cards": [
            {"id":"c1","title":"Plan it","project":"P","refine_session_id":"w1","refine_state":"live"}
          ]}
        }
        """)
        XCTAssertEqual(NeedsYouActivityRule.subject(from: refined)?.work, "Plan it")

        let named = try snapshot("""
        {"agents": {"waiting": [
          {"session_id":"w1","nickname":"Vex","name":"the row's name","project":"P","idle_seconds":4}
        ]}}
        """)
        XCTAssertEqual(NeedsYouActivityRule.subject(from: named)?.work, "the row's name")

        // The daemon publishes `card_title` only where the row would be
        // unnamed; the phone takes that line over the placeholder name and
        // never learns the placeholder string itself.
        let unnamed = try snapshot("""
        {"agents": {"waiting": [
          {"session_id":"w1","nickname":"Vex","name":"placeholder","card_title":"Dark Army's card",
           "project":"P","idle_seconds":4}
        ]}}
        """)
        XCTAssertEqual(NeedsYouActivityRule.subject(from: unnamed)?.work, "Dark Army's card")
    }

    func testAnUnnamedCardlessRowSaysNothingNeverThePlaceholder() throws {
        // The daemon publishes `unnamed: true` where the row wears its
        // placeholder name; with no card to name it, `work` is empty — the
        // Mac's `_compose_push_work` — so the phone's card and the Mac's
        // first update agree. The subject itself still stands.
        let bare = try snapshot("""
        {"agents": {"waiting": [
          {"session_id":"w1","nickname":"Vex","name":"placeholder","unnamed":true,
           "project":"P","idle_seconds":4}
        ]}}
        """)
        let subject = NeedsYouActivityRule.subject(from: bare)
        XCTAssertEqual(subject?.sessionId, "w1")
        XCTAssertEqual(subject?.work, "")

        // An older daemon sends no flag: the name draws, as it always did.
        let older = try snapshot("""
        {"agents": {"waiting": [
          {"session_id":"w1","nickname":"Vex","name":"placeholder","project":"P","idle_seconds":4}
        ]}}
        """)
        XCTAssertEqual(NeedsYouActivityRule.subject(from: older)?.work, "placeholder")
    }

    func testWorkIsClampedAtEightyWithAnEllipsis() throws {
        let long = String(repeating: "x", count: 200)
        let snap = try snapshot("""
        {
          "agents": {"waiting": [
            {"session_id":"w1","nickname":"Vex","project":"P","idle_seconds":4}
          ]},
          "board": {"cards": [
            {"id":"c1","title":"\(long)","project":"P","session_id":"w1","link_state":"live"}
          ]}
        }
        """)
        let work = try XCTUnwrap(NeedsYouActivityRule.subject(from: snap)?.work)
        XCTAssertEqual(work.count, NeedsYouActivityRule.workChars)
        XCTAssertTrue(work.hasSuffix("\u{2026}"))
        XCTAssertEqual(NeedsYouActivityRule.workChars, 80)
    }

    func testSinceIsTheFramesClockMinusTheIdleFigure() throws {
        let snap = try snapshot("""
        {"generated_at": 5000, "agents": {"waiting": [
          {"session_id":"w1","nickname":"Vex","project":"P","idle_seconds":123}
        ]}}
        """)
        XCTAssertEqual(NeedsYouActivityRule.subject(from: snap)?.since, 4877)
        // The daemon's own stamp on the row wins over the arithmetic: it is
        // the number the Mac's push carries, so the two ends agree exactly.
        let stamped = try snapshot("""
        {"generated_at": 5000, "agents": {"waiting": [
          {"session_id":"w1","nickname":"Vex","project":"P","idle_seconds":123,
           "quiet_since":4870}
        ]}}
        """)
        XCTAssertEqual(NeedsYouActivityRule.subject(from: stamped)?.since, 4870)
        // A permission entry is dated by its ask; the card still counts
        // from the row, the Mac's number.
        let asked = try snapshot("""
        {"generated_at": 5000, "agents": {"waiting": [
          {"session_id":"w1","nickname":"Vex","project":"P","idle_seconds":123,
           "quiet_since":4870}
        ]}, "permissions": [
          {"request_id":"r1","session_id":"w1","tool_name":"Bash","asked_at":4990}
        ]}
        """)
        XCTAssertEqual(asked.decisionItems.first?.since, 4990)
        XCTAssertEqual(NeedsYouActivityRule.subject(from: asked)?.since, 4870)
        // An undated frame leaves the clock at zero rather than inventing one.
        let undated = try snapshot("""
        {"agents": {"waiting": [
          {"session_id":"w1","nickname":"Vex","project":"P","idle_seconds":123}
        ]}}
        """)
        XCTAssertEqual(NeedsYouActivityRule.subject(from: undated)?.since, 0)
    }

    func testANicknamelessRowFallsBackToTheItemsTitle() throws {
        let snap = try snapshot("""
        {"agents": {"waiting": [
          {"session_id":"w1","name":"Bare","project":"P","idle_seconds":4}
        ]}}
        """)
        let subject = try XCTUnwrap(NeedsYouActivityRule.subject(from: snap))
        XCTAssertEqual(subject.nickname, "Bare")
        XCTAssertFalse(subject.slug.isEmpty)   // the session-id hash, never empty
    }

    // MARK: - the plan

    func testPlanNothingToNothingIsNone() {
        XCTAssertEqual(NeedsYouActivityRule.plan(current: nil, subject: nil), .none)
    }

    func testPlanNothingToSomethingIsStart() {
        let s = state()
        XCTAssertEqual(NeedsYouActivityRule.plan(current: nil, subject: s), .start(s))
    }

    func testPlanSameToSameIsNoneEvenWithAClockTick() {
        let a = state()
        XCTAssertEqual(NeedsYouActivityRule.plan(current: a, subject: a), .none)
        XCTAssertEqual(NeedsYouActivityRule.plan(current: a, subject: state(since: 101)), .none)
        XCTAssertEqual(NeedsYouActivityRule.plan(current: a, subject: state(since: 103)),
                       .update(state(since: 103)))
    }

    func testPlanChangedIsUpdate() {
        let a = state()
        let b = state("question", nickname: "Mira", slug: "mira", sessionId: "s2")
        XCTAssertEqual(NeedsYouActivityRule.plan(current: a, subject: b), .update(b))
        XCTAssertEqual(NeedsYouActivityRule.plan(current: a, subject: state(work: "x")),
                       .update(state(work: "x")))
        XCTAssertEqual(NeedsYouActivityRule.plan(current: a, subject: state("permission")),
                       .update(state("permission")))
    }

    func testPlanSomethingToNothingIsEnd() {
        XCTAssertEqual(NeedsYouActivityRule.plan(current: state(), subject: nil), .end)
    }

    // MARK: - what is standing

    func testAnActivityStillUpIsTheRememberedState() {
        let s = state()
        XCTAssertEqual(NeedsYouActivityRule.standing(remembered: s, activityState: .active,
                                                     listed: true), s)
        XCTAssertEqual(NeedsYouActivityRule.standing(remembered: s, activityState: .stale,
                                                     listed: true), s)
    }

    func testAnActivityEndedOutFromUnderTheControllerIsNothing() {
        let s = state()
        XCTAssertNil(NeedsYouActivityRule.standing(remembered: s, activityState: .ended,
                                                   listed: true))
        XCTAssertNil(NeedsYouActivityRule.standing(remembered: s, activityState: .dismissed,
                                                   listed: true))
        XCTAssertNil(NeedsYouActivityRule.standing(remembered: s, activityState: .active,
                                                   listed: false))
        XCTAssertNil(NeedsYouActivityRule.standing(remembered: s, activityState: nil,
                                                   listed: true))
        XCTAssertNil(NeedsYouActivityRule.standing(remembered: nil, activityState: .active,
                                                   listed: true))
    }

    func testAfterAnExternalEndTheNextSubjectIsAStartNeverAnUpdate() {
        // The Mac pushed `end` while the app was alive in the background (or
        // the person swiped the card off): the controller still remembers a
        // state, ActivityKit says ended, and the next agent must get a card.
        let gone = state()
        let next = state("question", nickname: "Mira", slug: "mira", sessionId: "s2")
        let current = NeedsYouActivityRule.standing(remembered: gone, activityState: .ended,
                                                    listed: true)
        XCTAssertEqual(NeedsYouActivityRule.plan(current: current, subject: next), .start(next))
        XCTAssertEqual(NeedsYouActivityRule.plan(current: current, subject: nil), .none)
        // Still up: the same picture is an update, as before.
        let up = NeedsYouActivityRule.standing(remembered: gone, activityState: .active,
                                               listed: true)
        XCTAssertEqual(NeedsYouActivityRule.plan(current: up, subject: next), .update(next))
    }

    // MARK: - the marker

    func testRegistrationIsGatedOnTheMacsMarkerWhichDecodesFalseWhenAbsent() throws {
        let older = try snapshot("{}")
        XCTAssertFalse(older.board.liveActivitySupported)
        let newer = try snapshot("""
        {"board": {"live_activity_supported": true}}
        """)
        XCTAssertTrue(newer.board.liveActivitySupported)
        XCTAssertEqual(PhoneActions.registerActivityToken, "register_activity_token")
    }

    func testTheControllerReadsTheMarkerOffEverySnapshotAndAnEmptyListRequestsNothing() throws {
        // An empty picture: the plan is `.none`, so no `Activity.request`
        // runs here; what is exercised is the marker read the token send is
        // gated on. Against the older Mac it reads false, so no
        // `register_activity_token` can be posted.
        let controller = LiveActivityController.shared
        let client = PhoneClient()
        controller.reconcile(snapshot: try snapshot("{}"), client: client)
        XCTAssertFalse(controller.supported)
        XCTAssertNil(controller.activity)
        controller.reconcile(snapshot: try snapshot("""
        {"board": {"live_activity_supported": true}}
        """), client: client)
        XCTAssertTrue(controller.supported)
        XCTAssertNil(controller.activity)
        XCTAssertNil(controller.current)
    }

    // MARK: - the fleet card

    func testWithoutTheFleetMarkerTheCardIsTodaysSubject() throws {
        let workingOnly = try snapshot("""
        {"agents": {"running": [{"session_id":"r1","nickname":"Vex","project":"P"}]},
         "counts": {"working": 1}}
        """)
        XCTAssertFalse(workingOnly.board.liveActivityFleet)
        XCTAssertNil(NeedsYouActivityRule.fleetState(from: workingOnly))
        XCTAssertNil(NeedsYouActivityRule.subject(from: workingOnly))
    }

    // MARK: - the question queue on the card

    private func ask(_ lane: String, _ source: String, _ at: Double, id: String = "a")
        -> ChiefQueueItem {
        ChiefQueueItem(id: id, question: "the secret phrase", at: at, lane: lane, source: source)
    }

    func testQueueFieldsCountEveryItemAndNameTheFirstBlockingOne() {
        let items = [ask("risky", "chief", 50, id: "a"),
                     ask("blocking", "card", 2000.9, id: "b"),
                     ask("blocking", "delegate", 1000, id: "c")]
        let q = NeedsYouActivityRule.queueFields(items)
        XCTAssertEqual(q.count, 3)
        XCTAssertEqual(q.topSource, "card")
        XCTAssertEqual(q.topSince, 2000)
    }

    func testQueueFieldsHaveNoTopWithoutABlockingItemOrWithAnUnknownSource() {
        let none = NeedsYouActivityRule.queueFields([ask("next", "chief", 9)])
        XCTAssertEqual(none.count, 1)
        XCTAssertEqual(none.topSource, "")
        XCTAssertEqual(none.topSince, 0)
        let odd = NeedsYouActivityRule.queueFields([ask("blocking", "mystery", 9)])
        XCTAssertEqual(odd.topSource, "")
        XCTAssertEqual(NeedsYouActivityRule.queueFields([]).count, 0)
        let unstamped = NeedsYouActivityRule.queueFields([ask("blocking", "delegate", 0)])
        XCTAssertEqual(unstamped.topSource, "delegate")
        XCTAssertEqual(unstamped.topSince, 0)
    }

    func testQueueFieldsLeaveSnoozedItemsOut() {
        var asleep = ask("blocking", "card", 2000, id: "s")
        asleep.snoozedUntil = 9_000_000_000
        let q = NeedsYouActivityRule.queueFields([ask("risky", "chief", 50, id: "a"), asleep])
        XCTAssertEqual(q.count, 1)
        XCTAssertEqual(q.topSource, "")
        XCTAssertEqual(q.topSince, 0)
    }

    func testQueueCountIsClampedAtNinetyNine() {
        let many = (0..<120).map { ask("next", "chief", 1, id: "i\($0)") }
        XCTAssertEqual(NeedsYouActivityRule.queueFields(many).count, 99)
    }

    func testTheFleetCardCarriesTheQueueOnlyWhereTheMacSaysSo() throws {
        func fleet(_ flag: Bool) throws -> NeedsYouAttributes.ContentState {
            let snap = try snapshot("""
            {
              "agents": {"running": [{"session_id":"r1","nickname":"Vex","project":"P"}]},
              "counts": {"working": 1, "idle": 0, "attention": 0},
              "board": {"live_activity_fleet": true, "live_activity_queue": \(flag)},
              "mission": {"chief_asks": [
                {"id":"a","lane":"blocking","source":"delegate","at":1700000000.5,
                 "question":"the secret phrase"}]}
            }
            """)
            return try XCTUnwrap(NeedsYouActivityRule.fleetState(from: snap))
        }
        let off = try fleet(false)
        XCTAssertNil(off.queueCount)
        XCTAssertEqual(off.queueTopSource, "")
        XCTAssertEqual(off.queueTopSince, 0)
        let on = try fleet(true)
        XCTAssertEqual(on.queueCount, 1)
        XCTAssertEqual(on.queueTopSource, "delegate")
        XCTAssertEqual(on.queueTopSince, 1_700_000_000)
        XCTAssertEqual(on.queueWords, "1 queued \u{00B7} an agent's question")
        XCTAssertFalse(on.queueWords?.contains("secret") ?? true)
    }

    func testSameSeesAQueueChange() {
        let a = NeedsYouAttributes.ContentState(working: 1, queueCount: 1,
                                                queueTopSource: "delegate", queueTopSince: 10)
        var b = a
        XCTAssertTrue(NeedsYouActivityRule.same(a, b))
        b.queueCount = 2
        XCTAssertFalse(NeedsYouActivityRule.same(a, b))
        b = a
        b.queueTopSource = "card"
        XCTAssertFalse(NeedsYouActivityRule.same(a, b))
        b = a
        b.queueTopSince = 20
        XCTAssertFalse(NeedsYouActivityRule.same(a, b))
    }

    func testTheSameStateWithoutQueueKeysIsStillEqual() {
        let a = NeedsYouAttributes.ContentState(working: 1)
        XCTAssertTrue(NeedsYouActivityRule.same(a, a))
    }

    func testAWorkingFleetDrawsCountsAndNoFace() throws {
        let snap = try snapshot("""
        {
          "agents": {"running": [
            {"session_id":"r1","nickname":"Vex","project":"P"}
          ]},
          "counts": {"working": 1, "idle": 0, "attention": 0, "subagents": 3},
          "fleet_figures": {"cost_usd": 1.5, "tokens_k": 45, "cost_measured": 1, "cost_rows": 1,
                            "cost_usd_hour": 4.2, "tokens_k_hour": 1100},
          "board": {"live_activity_fleet": true}
        }
        """)
        let state = try XCTUnwrap(NeedsYouActivityRule.fleetState(from: snap))
        XCTAssertEqual(state.working, 4)
        XCTAssertEqual(state.needsYou, 0)
        XCTAssertEqual(state.standingBy, 0)
        XCTAssertFalse(state.hasFace)
        XCTAssertEqual(state.costUsd, 1.5)
        XCTAssertEqual(state.tokensK, 45)
        XCTAssertEqual(state.costUsdHour, 4.2)
        XCTAssertEqual(state.tokensKHour, 1100)
    }

    func testAWaiterSitsOnTopOfTheCounts() throws {
        let snap = try snapshot("""
        {
          "agents": {"waiting": [
            {"session_id":"w1","nickname":"Vex","project":"P","idle_seconds":4}
          ]},
          "counts": {"working": 2, "idle": 0, "attention": 1},
          "fleet_figures": {"cost_usd": 2, "tokens_k": 10},
          "board": {"live_activity_fleet": true}
        }
        """)
        let subject = try XCTUnwrap(NeedsYouActivityRule.subject(from: snap))
        let state = try XCTUnwrap(NeedsYouActivityRule.fleetState(from: snap))
        XCTAssertTrue(state.hasFace)
        XCTAssertEqual(state.sessionId, subject.sessionId)
        XCTAssertEqual(state.nickname, subject.nickname)
        XCTAssertEqual(state.kind, subject.kind)
        XCTAssertEqual(state.working, 2)
        XCTAssertEqual(state.needsYou, 1)
        XCTAssertEqual(state.standingBy, 0)
        // The Mac's one number wins where it is sent: cards count too.
        var counted = snap
        counted.needsYou = try JSONDecoder().decode(
            NeedsYouSection.self, from: Data(#"{"available":true,"count":5}"#.utf8))
        XCTAssertEqual(NeedsYouActivityRule.fleetState(from: counted)?.needsYou, 5)
    }

    func testAQuietLeadLendsNoFaceAndAnAskingOneDoes() throws {
        for (extra, face) in [("", false), (#","questions":[{"text":"ok?"}]"#, true),
                              (#","waiting_reason":"failure""#, true)] {
            let snap = try snapshot("""
            {
              "agents": {"waiting": [
                {"session_id":"l1","nickname":"Alpha","project":"P","origin_by":"mission"\(extra)}
              ]},
              "counts": {"working": 1, "idle": 0, "attention": 1},
              "board": {"live_activity_fleet": true}
            }
            """)
            XCTAssertEqual(NeedsYouActivityRule.fleetState(from: snap)?.hasFace, face, extra)
        }
    }

    func testOnlyIdleRowsAreNotACard() throws {
        let snap = try snapshot("""
        {
          "agents": {"sleeping": [
            {"session_id":"s1","nickname":"Vex","project":"P"}
          ]},
          "counts": {"working": 0, "idle": 3, "attention": 0},
          "board": {"live_activity_fleet": true}
        }
        """)
        XCTAssertNil(NeedsYouActivityRule.fleetState(from: snap))
    }

    func testMissingFleetFiguresAreNilNeverZero() throws {
        let snap = try snapshot("""
        {
          "agents": {"running": [
            {"session_id":"r1","nickname":"Vex","project":"P"}
          ]},
          "counts": {"working": 1},
          "board": {"live_activity_fleet": true}
        }
        """)
        let state = try XCTUnwrap(NeedsYouActivityRule.fleetState(from: snap))
        XCTAssertNil(state.costUsd)
        XCTAssertNil(state.tokensK)
    }

    func testAFleetPictureUpdatesWhenTheFaceLeavesAndEndsWhenTheFleetDoes() {
        let fleet = state(sessionId: "s1", working: 1, needsYou: 1, standingBy: 0, costUsd: 1)
        let faceGone = state(sessionId: "", working: 1, needsYou: 0, standingBy: 0, costUsd: 1)
        XCTAssertEqual(NeedsYouActivityRule.plan(current: fleet, subject: faceGone), .update(faceGone))
        XCTAssertEqual(NeedsYouActivityRule.plan(current: fleet, subject: nil), .end)
    }

    func testSameTreatsAMissingCostAsDifferentFromZeroAndTheRegistrationSaysShapeTwo() {
        XCTAssertFalse(NeedsYouActivityRule.same(state(costUsd: nil), state(costUsd: 0)))
        XCTAssertEqual(
            LiveActivityController.registrationFields(token: "ab", env: "dev"),
            ["token": "ab", "env": "dev", "shape": "2"])
    }

    // MARK: - a review run waiting on picks

    private func reviewSnapshot(sessionId: String = "w1", extra: String = "",
                                waiting: String = "") throws -> Snapshot {
        try snapshot("""
        {
          "generated_at": 1000,
          "agents": {"waiting": [\(waiting)]\(extra)},
          "review": {"available": true, "runs": [
            {"id":"r-1","project":"P","state":"picks","session_id":"\(sessionId)",
             "started_at":500,"findings_at":900,
             "findings":[{"index":1,"line":"a"},{"index":2,"line":"b"}]}
          ]}
        }
        """)
    }

    func testARunInPicksIsTheSubjectWithItsBoundRowsNicknameAndFace() throws {
        let snap = try reviewSnapshot(
            waiting: #"{"session_id":"w1","nickname":"Vex","project":"P","idle_seconds":40}"#)
        // The bound session's plain wait is the run's, never a second entry.
        XCTAssertEqual(snap.decisionItems.map(\.target.key), ["r:r-1"])
        let subject = try XCTUnwrap(NeedsYouActivityRule.subject(from: snap))
        XCTAssertEqual(subject.kind, "picks")
        XCTAssertEqual(subject.runId, "r-1")
        XCTAssertEqual(subject.sessionId, "w1")
        XCTAssertEqual(subject.nickname, "Vex")
        XCTAssertEqual(subject.slug, "vex")
        XCTAssertEqual(subject.since, 900)
        XCTAssertEqual(subject.kindWord, "pick fixes")
    }

    func testAnUnboundRunSaysItsProjectWithNoFaceAndNoSession() throws {
        let snap = try reviewSnapshot(sessionId: "")
        let subject = try XCTUnwrap(NeedsYouActivityRule.subject(from: snap))
        XCTAssertEqual(subject.kind, "picks")
        XCTAssertEqual(subject.runId, "r-1")
        XCTAssertEqual(subject.nickname, "P")
        XCTAssertEqual(subject.slug, "")
        XCTAssertEqual(subject.sessionId, "")
        XCTAssertEqual(subject.work, "")
        XCTAssertTrue(subject.hasFace)
    }

    func testAPromptOnTheBoundSessionOutranksTheRun() throws {
        let snap = try snapshot("""
        {
          "generated_at": 1000,
          "agents": {"running": [
            {"session_id":"w1","nickname":"Vex","project":"P","idle_seconds":5}]},
          "permissions": [
            {"request_id":"pr","session_id":"w1","tool_name":"Bash","description":"ls"}
          ],
          "review": {"available": true, "runs": [
            {"id":"r-1","project":"P","state":"picks","session_id":"w1","findings_at":900}
          ]}
        }
        """)
        let subject = try XCTUnwrap(NeedsYouActivityRule.subject(from: snap))
        XCTAssertEqual(subject.kind, "permission")
        XCTAssertEqual(subject.sessionId, "w1")
        XCTAssertEqual(subject.runId, "")
    }

    func testARunOutranksAPlainWaitingRow() throws {
        let snap = try reviewSnapshot(
            sessionId: "",
            waiting: #"{"session_id":"w2","nickname":"Cipher","project":"P","idle_seconds":900}"#)
        XCTAssertEqual(NeedsYouActivityRule.subject(from: snap)?.runId, "r-1")
    }

    func testAChangedRunIdIsAnUpdate() {
        let a = NeedsYouAttributes.ContentState(nickname: "P", kind: "picks",
                                                since: 900, runId: "r-1")
        var b = a
        b.runId = "r-2"
        XCTAssertFalse(NeedsYouActivityRule.same(a, b))
        XCTAssertEqual(NeedsYouActivityRule.plan(current: a, subject: b), .update(b))
        XCTAssertEqual(NeedsYouActivityRule.kindWord(.reviewPicks), "picks")
    }

    // MARK: - a card parked on a decision

    func testADecisionWearsItsBoundAgentsFaceWithKindQuestion() throws {
        let snap = try snapshot("""
        {
          "generated_at": 1000,
          "agents": {"waiting": [
            {"session_id":"w1","nickname":"Vex","project":"P","idle_seconds":40}
          ]},
          "board": {"cards": [
            {"id":"dd1","title":"Rework","project":"P","session_id":"w1",
             "decision_question":"Keep it?","decision_due":true}
          ]}
        }
        """)
        XCTAssertEqual(snap.decisionItems.map(\.wire), [.decision])
        let subject = try XCTUnwrap(NeedsYouActivityRule.subject(from: snap))
        XCTAssertEqual(subject.sessionId, "w1")
        XCTAssertEqual(subject.kind, "question")
        XCTAssertEqual(subject.nickname, "Vex")
        XCTAssertEqual(subject.slug, "vex")
        XCTAssertEqual(subject.since, 960)
    }

    func testADecisionWithNoLiveAgentIsNoSubject() throws {
        let snap = try snapshot("""
        {
          "agents": {},
          "board": {"cards": [
            {"id":"dd1","title":"Rework","project":"P","session_id":"gone",
             "decision_question":"Keep it?","decision_due":true},
            {"id":"dd2","title":"Other","project":"P",
             "decision_question":"Which?","decision_due":true}
          ]}
        }
        """)
        XCTAssertEqual(snap.decisionItems.count, 2)
        XCTAssertNil(NeedsYouActivityRule.subject(from: snap))
    }

    // MARK: - the note the widgets read

    func testTheWidgetNoteNamesTheRoadsPileAndTheNextCards() throws {
        let client = PhoneClient()
        client.snapshot = try snapshot("""
        {
          "generated_at": 1000,
          "counts": {"working": 1},
          "needs_you": {"available": true, "count": 0},
          "agents": {
            "waiting": [{"session_id":"w1","nickname":"Vex","project":"P","name":"Old wait"}],
            "running": [{"session_id":"r1","nickname":"Cipher","project":"P",
                         "card_title":"Map tiles"},
                        {"session_id":"r2","project":"P","name":"session-9f","unnamed":true}]
          },
          "board": {"counts": {"done": 54}},
          "work_road": {"available": true, "projects": [{"project": "P",
            "merge": {"count": 9, "cards": [{"id":"m1","title":"Climb ahead"}]},
            "queue": {"count": 3, "cards": [{"id":"q1","title":"Last map"},
              {"id":"q2","title":"Night colours"},{"id":"q3","title":"Fourth"}]}}]}
        }
        """)
        let note = client.widgetNote()
        XCTAssertEqual(note.toReview, 9)
        XCTAssertEqual(note.nextUp.map(\.id), ["m1", "q1", "q2"])
        XCTAssertEqual(note.nextUp.map(\.queued), [false, true, true])
        XCTAssertEqual(note.fleet.map(\.sessionId), ["r1", "r2", "w1"])
        XCTAssertFalse(note.fleet.contains { $0.rule == "alert" }, "nobody needs you")
        XCTAssertEqual(note.fleet.first?.project, "P")
        XCTAssertEqual(note.fleet[1].name, "")
        XCTAssertEqual(note.fleet[1].doing, "P", "no made-up name")
        XCTAssertNil(note.chiefWaiting, "this Mac publishes no queue")
    }

    func testUnpairingClearsTheWidgetsNote() throws {
        // GitHub builds the app unsigned, and iOS refuses an unsigned app the
        // folder it shares with its widgets. A signed build always runs this.
        try XCTSkipIf(FleetSummary.fileURL() == nil,
                      "this build is unsigned, so iOS refuses it the widgets' shared folder")
        func holding(_ token: String) -> PhoneClient {
            let client = PhoneClient()
            client.standForTests(record: PairingRecord(
                token: token, host: "10.0.0.2", hosts: ["10.0.0.2"], port: 19875,
                deviceId: "dev", relayKey: "", relayURL: "", sendCtr: 0, recvCtr: 0,
                homeKey: "", homeSendCtr: 0, homeRecvCtr: 0))
            return client
        }
        let dropped = UUID().uuidString
        let client = holding(dropped)
        // A background or voice check-in still in flight, its own client.
        let late = holding(dropped)
        XCTAssertEqual(FleetSummary(needsYou: 1, fleet: [.init(name: "Vex")]).store(), "")
        client.forgetPairedState()
        XCTAssertNil(FleetSummary.load())
        late.publishWidgetSummary()
        XCTAssertNil(FleetSummary.load(), "a late answer puts no names back")
        holding(UUID().uuidString).publishWidgetSummary()
        XCTAssertNotNil(FleetSummary.load(), "another pairing still writes")
        FleetSummary.clear()
    }
}
