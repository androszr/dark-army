import XCTest
@testable import BobPanel

/// Made-up goals for the Autopilot tests and pictures: a stopped one, two
/// that run, a paused one and a finished one. No client is ever started.
@MainActor
enum AutopilotFixtures {
    /// The invented day (`AskFixtures`), Cipher working on a step of `g1`.
    static func snapshot(asking: Bool = true, long: Bool = false) throws -> Snapshot {
        try AskFixtures.snapshot { picture in
            var board = picture["board"] as? [String: Any] ?? [:]
            var cards = board["cards"] as? [[String: Any]] ?? []
            cards.removeAll { $0["session_id"] as? String == "cipher-1" }
            cards.append(["id": "g1", "kind": "goal", "title": "Retry button for failed links",
                          "project": "magpie", "root": "/w/magpie", "column_name": "in_progress"])
            cards.append(["id": "g3", "kind": "goal", "title": "Passkeys on the web app",
                          "project": "trailhead-api", "root": "/w/t", "column_name": "backlog"])
            cards.append(["id": "s3", "title": "Say which links will never work" + tail(long),
                          "goal_id": "g1", "project": "magpie", "root": "/w/magpie",
                          "column_name": "in_progress",
                          "session_id": asking ? "cipher-1" : "nobody"])
            board["cards"] = cards
            board["available"] = true
            picture["board"] = board
        }
    }

    static func tail(_ long: Bool) -> String {
        long ? String(repeating: " and one more long word", count: 8) : ""
    }

    static func list(_ extra: Int = 0, long: Bool = false) throws -> AutopilotList {
        var goals: [[String: Any]] = [
            ["id": "g1", "title": "Retry button for failed links" + tail(long), "project": "magpie",
             "state": "running", "state_words": "Running", "done": 2, "total": 5],
            ["id": "g2", "title": "Calmer notifications", "project": "trailhead-api",
             "state": "running", "state_words": "Running", "done": 6, "total": 8],
            ["id": "g3", "title": "Passkeys on the web app", "project": "trailhead-api",
             "state": "paused", "state_words": "Paused", "done": 1, "total": 4],
            ["id": "g4", "title": "Weather widget, first version", "project": "pocket-weather",
             "state": "finished", "state_words": "Finished", "done": 7, "total": 7]]
        for index in 0..<extra {
            goals.append(["id": "x\(index)", "title": "Another goal \(index)" + tail(long),
                          "project": "magpie", "state": "finished", "state_words": "Finished"])
        }
        return try LibraryFixtures.decode(["supported": true, "available": true, "goals": goals])
    }

    static func need(_ kind: String, _ card: String, _ words: String) -> [String: Any] {
        ["kind": kind, "card_id": card, "words": words]
    }

    static func page(needs: [[String: Any]] = [], state: String = "running",
                     long: Bool = false, bare: Bool = false) throws -> AutopilotPage {
        if bare {
            return try LibraryFixtures.decode(["supported": true, "available": true,
                                               "detail": ["header": ["id": "g1", "title": "A new goal"]]])
        }
        let steps: [(String, String, String, String)] = [
            ("s1", "Count the tries on each link", "merged", "done"),
            ("s2", "Wait 2 s, 8 s, 30 s between tries", "merged", "done"),
            ("s3", "Say which links will never work", "building", "running"),
            ("s4", "Failed links get a Retry button", "planned", "next"),
            ("s5", "Show the tries on the phone", "planned", "waiting")]
        var rows: [[String: Any]] = []
        for (index, step) in steps.enumerated() {
            var row: [String: Any] = ["card_id": step.0, "number": index + 1, "step": index + 1]
            row["title"] = step.1 + tail(long)
            row["chip"] = step.2
            row["route_state"] = step.3
            row["route_words"] = "Step \(index + 1) · \(step.3)"
            if index == 0 {
                row["verdict"] = "SHIP"
                row["recap"] = "Each link counts its tries."
            }
            rows.append(row)
        }
        let header: [String: Any] = [
            "id": "g1", "title": "Retry button for failed links" + tail(long), "project": "magpie",
            "state": state, "state_words": state == "paused" ? "Paused" : "Running",
            "done": 2, "total": 5, "running": 1,
            "days_words": "1 day left", "budget_words": "Budget: half of each five-hour window",
            "goal_for": "People can send any link and trust that Magpie keeps trying."]
        let trouble: [[String: Any]] = [
            ["at": 1, "when_words": "21 Dec 16:40", "words": "A check timed out on the first try" + tail(long),
             "held_minutes": 12, "card_id": "s2"]]
        let charter: [String: Any] = [
            "outcomes": [["words": "A failed link is tried 3 times before it shows as failed", "met": true],
                         ["words": "The Retry button works from the Mac and the phone", "met": false]],
            "next": ["Mira finishes the wording, then the phone step starts."]]
        return try LibraryFixtures.decode([
            "supported": true, "available": true,
            "detail": ["header": header, "needs_you": needs, "cards": rows,
                       "trouble": trouble, "charter": charter]])
    }

    static var asking: InboxItem {
        AskFixtures.item(.question, "Cipher", session: "cipher-1", project: "magpie", since: 100)
    }

    static func lessons(_ version: Int = 12, _ text: String = "Keep each step small enough to merge in one sitting.")
        throws -> PilotLessonsReport {
        try LibraryFixtures.decode([
            "available": true, "version": version, "text": text, "limit": 8000,
            "versions": [["version": version, "label": "Today 14:20 · you", "chars": 52,
                          "text": text, "current": true],
                         ["version": version - 1, "label": "18 Dec · a pilot", "chars": 40,
                          "text": "Put the step that needs an answer first.", "current": false]]])
    }

    /// The page as it stands after both reads.
    static func state(_ page: AutopilotPage, extra: Int = 0, long: Bool = false) throws -> AutopilotPageState {
        let state = AutopilotPageState(presses: LibraryFixtures.presses())
        state.apply(list: try list(extra, long: long))
        state.apply(page: page, for: state.selected)
        return state
    }

    static func client(_ snapshot: Snapshot) -> DaemonClient {
        let client = DaemonClient()
        client.snapshot = snapshot
        return client
    }
}

/// Which entries belong to a goal, how the goals are grouped and what each
/// need is pressed with.
@MainActor
final class AutopilotRulesTests: XCTestCase {
    private typealias F = AutopilotFixtures

    private func needs(_ rows: [[String: Any]]) throws -> [AutopilotNeed] {
        try F.page(needs: rows).detail.needsYou
    }

    func testTheGoalsThatNeedYouStandFirstAndNoneIsListedTwice() throws {
        let goals = try F.list().goals
        let groups = AutopilotRules.groups(goals, needing: ["g2"])
        XCTAssertEqual(groups.map(\.group), [.needsYou, .running, .paused, .finished])
        XCTAssertEqual(groups.flatMap { $0.goals.map(\.id) }, ["g2", "g1", "g3", "g4"])
        XCTAssertEqual(AutopilotRules.groups(goals, needing: []).map(\.group),
                       [.running, .paused, .finished], "an empty group is not drawn")
    }

    func testALoopWhoseWeekEndedIsPaused() {
        XCTAssertEqual(AutopilotRules.group(state: "lapsed", needsYou: false), .paused)
        XCTAssertEqual(AutopilotRules.group(state: "idle", needsYou: false), .paused)
        XCTAssertEqual(AutopilotRules.group(state: "lapsed", needsYou: true), .needsYou)
    }

    func testAnEntryIsMatchedByCardBySessionAndNotAtAll() throws {
        let cards = try F.snapshot().board.cards
        let subjects = AutopilotRules.subjects(goal: "g1", steps: ["s2"], board: cards)
        XCTAssertEqual(subjects.cards, ["g1", "s2", "s3"])
        XCTAssertEqual(subjects.sessions, ["cipher-1"])
        let items = [F.asking, AskFixtures.check, AskFixtures.item(.endedWork, "Done?", card: "s2")]
        XCTAssertEqual(AutopilotRules.entries(for: subjects, in: items).map(\.title), ["Cipher", "Done?"])
        // A parked refusal still said is matched by its card: it names no session.
        var parked = AskModel.asks([AskFixtures.parkedItem],
                                   in: try AskFixtures.parked())[0]
        parked.id = .decision(card: "s2")
        var elsewhere = parked
        elsewhere.id = .decision(card: "other")
        XCTAssertEqual(AutopilotRules.asks([parked, elsewhere], of: subjects).map(\.id), [parked.id])
    }

    func testANeedAnEntrySaysIsListedOnce() throws {
        let cards = try F.snapshot().board.cards
        let all = try needs([F.need("permission", "s3", "It waits on a permission"),
                             F.need("stop", "s2", "The review said STOP"),
                             F.need("renew", "g1", "This loop's week ends today")])
        let bySession = AutopilotRules.rest(all, entries: [F.asking], board: cards)
        XCTAssertEqual(bySession.map(\.kind), ["stop", "renew"])
        let byCard = AutopilotRules.rest(
            all, entries: [AskFixtures.item(.endedWork, "x", card: "s2"),
                           AskFixtures.item(.decision, "y", card: "g1")], board: cards)
        XCTAssertEqual(byCard.map(\.kind), ["permission", "renew"], "a renewal is never hidden")
    }

    func testAStepSaysItsPlaceAndHowItsCardFared() throws {
        func row(_ chip: String, _ route: String) throws -> AutopilotCardRow {
            try LibraryFixtures.decode(["number": 2, "chip_words": chip, "route_words": route])
        }
        XCTAssertEqual(AutopilotRules.stepWords(try row("review said STOP", "Step 2 · running"),
                                                stop: "Step 2 · running"),
                       "Step 2 · running · review said STOP")
        XCTAssertEqual(AutopilotRules.stepWords(try row("done", "Step 2 · Done"), stop: nil),
                       "Step 2 · Done")
        XCTAssertEqual(AutopilotRules.stepWords(try row("planned", ""), stop: nil), "planned")
    }

    func testEachKindHasItsButton() {
        for kind in ["stop", "conflict", "checks_failed", "blocked", "stalled"] {
            XCTAssertEqual(AutopilotRules.press(kind), .fix, kind)
        }
        for kind in ["decision", "goal_decision", "permission", "manual", "one_day_new"] {
            XCTAssertEqual(AutopilotRules.press(kind), .openCard, kind)
        }
        XCTAssertEqual(AutopilotRules.press("renew"), .renew)
        XCTAssertEqual(AutopilotRules.press("paused"), .goOn)
    }
}
