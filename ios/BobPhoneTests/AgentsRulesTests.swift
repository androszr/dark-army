import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// The Agents list's rules (`AgentsRules`): groups, order, words, the filter,
/// one row per session.
final class AgentsRulesTests: XCTestCase {
    private typealias Member = AgentsRules.Member

    private func member(_ id: String, _ bucket: String, waitingSince: Double = 0,
                        startedAt: Double? = nil, restedAt: Double = 0,
                        project: String = "") -> Member {
        Member(key: id, sessionId: id, bucket: bucket, project: project,
               waitingSince: waitingSince, startedAt: startedAt, restedAt: restedAt)
    }

    private func ids(_ groups: [AgentsRules.Group: [Member]],
                     _ group: AgentsRules.Group) -> [String] {
        (groups[group] ?? []).map(\.sessionId)
    }

    func testEveryRowOfTheGroupTable() {
        XCTAssertEqual(AgentsRules.group(bucket: "waiting", asks: false, lead: false), .waiting)
        XCTAssertEqual(AgentsRules.group(bucket: "running", asks: true, lead: false), .working)
        XCTAssertEqual(AgentsRules.group(bucket: "running", asks: false, lead: false), .working)
        for bucket in ["sleeping", "finished", "abandoned"] {
            XCTAssertEqual(AgentsRules.group(bucket: bucket, asks: false, lead: false), .resting)
        }
        XCTAssertEqual(AgentsRules.group(bucket: "sleeping", asks: true, lead: true), .waiting)
        for bucket in ["waiting", "running", "sleeping", ""] {
            XCTAssertEqual(AgentsRules.group(bucket: bucket, asks: false, lead: true), .leads)
        }
    }

    func testAWaitingAgentIsAlwaysFirstInAgents() {
        let rows = [member("new-run", "running", startedAt: 9_000),
                    member("minute", "waiting", waitingSince: 9_940, startedAt: 9_900),
                    member("yesterday", "waiting", waitingSince: 100, startedAt: 50),
                    member("undated", "waiting")]
        let groups = AgentsRules.arrange(rows: rows, leads: [], asking: [])
        XCTAssertEqual(AgentsRules.Group.allCases.first, .waiting)
        XCTAssertEqual(ids(groups, .waiting), ["yesterday", "minute", "undated"])
        XCTAssertEqual(ids(groups, .working), ["new-run"])
    }

    func testTiesAreStableAndTheOtherGroupsNewestFirst() {
        let rows = [member("b", "waiting", waitingSince: 5), member("a", "waiting", waitingSince: 5),
                    member("old", "running", startedAt: 1), member("new", "running", startedAt: 2),
                    member("first", "finished", restedAt: 10), member("last", "sleeping", restedAt: 20)]
        let groups = AgentsRules.arrange(rows: rows.shuffled(), leads: [], asking: [])
        XCTAssertEqual(ids(groups, .waiting), ["a", "b"])
        XCTAssertEqual(ids(groups, .working), ["new", "old"])
        XCTAssertEqual(ids(groups, .resting), ["last", "first"])
    }

    func testLeadsTheChiefAndOneRowPerSession() {
        let rows = [member("asks", "waiting", waitingSince: 5), member("helps", "running"),
                    member("helps", "running"), member("chief", "running"),
                    member("agent", "running")]
        let leads = [AgentsRules.Lead(tab: "", sessionId: "quiet"),
                     AgentsRules.Lead(tab: "t2", sessionId: "asks"),
                     AgentsRules.Lead(tab: "t3", sessionId: "helps"),
                     AgentsRules.Lead(tab: "c", sessionId: "chief", chief: true),
                     AgentsRules.Lead(tab: "t4", sessionId: "")]
        let groups = AgentsRules.arrange(rows: rows, leads: leads, asking: ["asks", "chief"])
        XCTAssertEqual((groups[.waiting] ?? []).map(\.key), ["lead:t2"])
        XCTAssertEqual((groups[.leads] ?? []).map(\.key), ["lead:", "lead:t3", "lead:t4"])
        XCTAssertEqual(ids(groups, .working), ["agent"])
        let all = groups.values.joined().map(\.sessionId)
        XCTAssertFalse(all.contains("chief"))
        XCTAssertEqual(all.filter { $0 == "helps" }.count, 1)
    }

    func testNoMissionMeansNoLeads() {
        let groups = AgentsRules.arrange(rows: [member("a", "running")], leads: [], asking: [])
        XCTAssertNil(groups[.leads])
    }

    func testTheEndWords() {
        func word(_ group: AgentsRules.Group, _ bucket: String, left: String = "",
                  finish: String = "") -> String {
            AgentsRules.endWord(group: group, bucket: bucket, finishWord: finish,
                                waited: "4 min", left: left, running: "12 min").words
        }
        XCTAssertEqual(word(.waiting, "waiting"), "4 min")
        XCTAssertEqual(word(.working, "running",
                            left: AgentsRules.timeLeft(remainingSeconds: 480, over: false)),
                       "8 min left")
        for left in [AgentsRules.timeLeft(remainingSeconds: nil, over: false),
                     AgentsRules.timeLeft(remainingSeconds: 480, over: true),
                     AgentsRules.timeLeft(remainingSeconds: 0, over: false)] {
            XCTAssertEqual(word(.working, "running", left: left), "12 min")
        }
        XCTAssertEqual(word(.resting, "finished"), "Done")
        XCTAssertEqual(word(.resting, "finished", finish: "done"), "Done")
        XCTAssertEqual(word(.resting, "finished", finish: "cut"), "Cut off")
        XCTAssertEqual(word(.resting, "abandoned"), "Stopped unexpectedly")
        XCTAssertEqual(word(.resting, "sleeping"), "")
        XCTAssertEqual(word(.leads, "sleeping"), "")
    }

    func testTheLineUnderTheName() {
        XCTAssertEqual(AgentsRules.detail(ask: "Asks a thing", summary: "s", card: "c",
                                          withWho: "", helpers: 2, marks: ["tab gone"]),
                       "Asks a thing · 2 helpers · tab gone")
        XCTAssertEqual(AgentsRules.detail(ask: "", summary: "", card: "Card", withWho: "",
                                          helpers: 1, marks: []), "Card · 1 helper")
        XCTAssertEqual(AgentsRules.detail(ask: "", summary: "", card: "", withWho: "",
                                          helpers: 0, marks: []), "Nothing to do")
        XCTAssertEqual(AgentsRules.leadDetail(ask: "", topic: "", label: "main",
                                              status: "off", helpers: 0), "Not running")
    }

    func testTheFilterAndItsLine() {
        let rows = [member("a", "waiting", waitingSince: 1, project: "p"),
                    member("b", "waiting", waitingSince: 2, project: "q"),
                    member("c", "waiting", waitingSince: 3, project: "q"),
                    member("d", "waiting", waitingSince: 4, project: "r")]
        let groups = AgentsRules.arrange(rows: rows, leads: [], asking: [])
        XCTAssertEqual(ids(AgentsRules.filtered(groups, project: "p", terminals: nil),
                           .waiting), ["a"])
        XCTAssertEqual(AgentsRules.waitingOutside(groups, project: "p", terminals: nil), 3)
        XCTAssertEqual(AgentsRules.outsideLine(3, project: "p", terminals: false),
                       "3 more wait in other projects")
        XCTAssertEqual(AgentsRules.outsideLine(1, project: "p", terminals: false),
                       "1 more waits in other projects")
        XCTAssertEqual(AgentsRules.outsideLine(0, project: "p", terminals: false), "")
        XCTAssertEqual(ids(AgentsRules.filtered(groups, project: "", terminals: ["b"]),
                           .waiting), ["b"])
        XCTAssertEqual(AgentsRules.filterLine(project: "", terminals: false), "")
        XCTAssertEqual(AgentsRules.filterLine(project: "", terminals: true),
                       "Only with a terminal")
    }

    func testARowWithAnOpenMenuStaysWhereItWas() throws {
        let before = AgentsRules.arrange(
            rows: [member("a", "running", startedAt: 2), member("b", "running", startedAt: 1)],
            leads: [], asking: [])
        let anchor = try XCTUnwrap(AgentsRules.anchor(of: "b", in: before))
        let after = AgentsRules.arrange(
            rows: [member("a", "running", startedAt: 2),
                   member("b", "waiting", waitingSince: 9)],
            leads: [], asking: [])
        let held = AgentsRules.steady(after, anchors: ["b": anchor])
        XCTAssertEqual(ids(held, .working), ["a", "b"])
        XCTAssertEqual(ids(held, .waiting), [])
    }

    func testAMenusHoldOnARowRunsOutAndTheOthersDoNot() {
        XCTAssertTrue(AgentsRules.pinHolds(reason: "menu", since: 0, now: 59))
        XCTAssertFalse(AgentsRules.pinHolds(reason: "menu", since: 0, now: 60))
        XCTAssertTrue(AgentsRules.pinHolds(reason: "undo", since: 0, now: 600))
    }

    func testALeadsTabIsOpenedOncePerPush() {
        XCTAssertEqual(AgentsRules.leadToOpen("t2", taken: false, extra: ["t2"]), "t2")
        XCTAssertNil(AgentsRules.leadToOpen("t2", taken: true, extra: ["t2"]))
        XCTAssertNil(AgentsRules.leadToOpen("", taken: false, extra: ["t2"]))
        XCTAssertNil(AgentsRules.leadToOpen("gone", taken: false, extra: ["t2"]))
    }

    func testAMiddleRowsEdgeHasNoTopOrFoot() {
        let rect = CGRect(x: 0, y: 0, width: 100, height: 50)
        func crosses(_ first: Bool, _ last: Bool) -> (top: Bool, foot: Bool) {
            let path = AgentsCardOutline(first: first, last: last).path(in: rect)
                .strokedPath(.init(lineWidth: 2))
            return (path.contains(CGPoint(x: 50, y: 0)), path.contains(CGPoint(x: 50, y: 50)))
        }
        XCTAssertTrue(crosses(false, false) == (false, false))
        XCTAssertTrue(crosses(true, false) == (true, false))
        XCTAssertTrue(crosses(false, true) == (false, true))
        XCTAssertTrue(crosses(true, true) == (true, true))
    }
}

/// The list itself, drawn.
@MainActor
final class AgentsListDrawnTests: XCTestCase {
    private var spokenBefore: Bool?

    override func setUp() async throws {
        spokenBefore = SpokenScreen.set(true)
        XCTAssertNotNil(spokenBefore, "the screen's labels cannot be read")
    }

    override func tearDown() async throws {
        SpokenScreen.set(spokenBefore ?? false)
    }

    /// The rows drawn, then the same page's work while it is pulled down a
    /// second time and an age that moves with nothing published on the client.
    func testAnAbandonedAgentAndAnAbandonedLeadReachADrawnRow() async throws {
        // A pretend Mac whose home address never answers: its clock stands
        // still, so a pull stays out until the client is stopped.
        let mac = PretendMac()
        mac.home = .silent
        let client = PhoneClient(world: mac.world)
        defer { client.stop() }
        // Each picture is newer than the last, or it would be dropped as late.
        var stamp = 0
        func picture(_ digest: String, waiting: String = "",
                     working: Int = 0) -> Data {
            stamp += 1
            let running = (0..<working).map {
                """
                {"session_id":"run\($0)","nickname":"Run\($0)","started_at":1,
                 "last_summary":"Working through step \($0)"}
                """
            }.joined(separator: ",")
            return Data("""
            {"generated_at":\(stamp),"state_digest":"\(digest)","agents":{"abandoned":[
              {"session_id":"gone","nickname":"Ghost","last_summary":"Left behind"},
              {"session_id":"lead","nickname":"Alpha","name":"Sorting"}],
              "waiting":[\(waiting)],"running":[\(running)]},
             "mission":{"available":true,"session_id":"lead","main_name":"Wraith"}}
            """.utf8)
        }
        func apply(_ body: Data) -> PhoneClient.StateOutcome {
            client.applyStateForTests(body, record: mac.record, route: .lan)
        }
        func unchanged(_ digest: String) {
            XCTAssertEqual(apply(Data("""
            {"unchanged":true,"state_digest":"\(digest)","generated_at":\(stamp)}
            """.utf8)), .unchanged)
        }
        client.start(record: mac.record)
        XCTAssertEqual(apply(picture("d1")), .applied)
        XCTAssertEqual(FleetView.found("lead", in: client.snapshot)?.category, .abandoned)
        let pull = Task { await client.refreshNow() }

        let list = NavigationStack { FleetView(client: client, terminalsOnly: .constant(false)) }
            .environmentObject(PhoneSheetRouter())
            .environmentObject(PhoneProjectChoice(
                defaults: UserDefaults(suiteName: "agents-drawn")!))
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: list)
        window.makeKeyAndVisible()
        defer {
            window.isHidden = true
            window.rootViewController = nil
        }
        var said: [String] = []
        func says(_ words: String..., seconds: Double = 10) async throws -> Bool {
            let deadline = Date().addingTimeInterval(seconds)
            repeat {
                try await Task.sleep(nanoseconds: 50_000_000)
                said = []
                BoardStageScreenTests.elements(window) {
                    if let label = $0.accessibilityLabel { said.append(label) }
                }
                if said.contains(where: { label in words.allSatisfy(label.contains) }) {
                    return true
                }
            } while Date() < deadline
            return false
        }
        let ghost = try await says("Ghost", "Stopped unexpectedly")
        XCTAssertTrue(ghost, "\(said)")
        let lead = try await says("Wraith")
        XCTAssertTrue(lead, "\(said)")

        // The first pull is not judged: it pays once for drawing the line at
        // all. It ends here, and the first draw's work is left to finish.
        let first = try await says("Checking with the Mac")
        XCTAssertTrue(first, "\(said)")
        client.stop()
        await pull.value
        func letItGoQuiet() async throws {
            var before = WorkCounted.instructions()
            for _ in 0..<20 {
                try await Task.sleep(nanoseconds: 100_000_000)
                let now = WorkCounted.instructions()
                if now - before < 40_000_000 { return }
                before = now
            }
        }

        // Pulled again, with a roster the size of a busy Mac's: one unchanged
        // answer while the line types.
        client.start(record: mac.record)
        XCTAssertEqual(apply(picture("d2", working: 20)), .applied)
        try await letItGoQuiet()
        let again = Task { await client.refreshNow() }
        let pulled = try await says("Checking with the Mac")
        XCTAssertTrue(pulled && client.refreshing, "\(said)")
        func halfSecond(_ digest: String) async throws -> (million: UInt64, ms: Double) {
            let instructions = WorkCounted.instructions()
            let time = WorkCounted.threadTime()
            unchanged(digest)
            try await Task.sleep(nanoseconds: 500_000_000)
            return ((WorkCounted.instructions() - instructions) / 1_000_000,
                    WorkCounted.threadTime() - time)
        }
        let counts = WorkCounted.counts
        let work = try await halfSecond("d2")
        XCTAssertTrue(client.refreshing, "the pull came in before it was counted")
        client.stop()
        await again.value
        XCTAssertFalse(client.refreshing)
        if counts {
            print("agents pulled: \(work.million) million instructions, \(Int(work.ms)) ms")
            XCTAssertLessThan(work.million, 1_000, "pulled: million instructions")
        } else {
            XCTAssertEqual(apply(picture("d3", working: 20)), .applied)
            try await letItGoQuiet()
            let still = try await halfSecond("d3")
            print("agents pulled: \(Int(work.ms)) ms, not pulled: \(Int(still.ms)) ms")
            // A page at rest can cost next to nothing, and five times that is
            // no measure: the typed line alone may cost up to 200 ms.
            XCTAssertLessThan(work.ms, max(still.ms * 5, 200), "pulled: ms of the main thread")
        }

        // An age passes a minute, and only an unchanged answer arrives. A
        // slow machine may draw the row too late to see it young, so each
        // try leaves it longer.
        var young = false
        var since = 0.0
        var digest = ""
        for attempt in 1...3 where !young {
            since = Date().timeIntervalSince1970 - [59.6, 57, 50][attempt - 1]
            digest = "age\(attempt)"
            XCTAssertEqual(apply(picture(digest, waiting: """
            {"session_id":"tick\(attempt)","nickname":"Tick\(attempt)","quiet_since":\(since)}
            """)), .applied)
            let drawn = try await says("Tick\(attempt)")
            XCTAssertTrue(drawn, "\(said)")
            young = said.contains { $0.contains("Tick\(attempt)") && $0.contains("under a minute") }
        }
        XCTAssertTrue(young, "\(said)")
        let over = since + 60.1 - Date().timeIntervalSince1970
        try await Task.sleep(nanoseconds: UInt64(max(0, over) * 1_000_000_000))
        unchanged(digest)
        let aged = try await says("Tick", "1 min", seconds: 6)
        XCTAssertTrue(aged, "\(said)")
    }
}
