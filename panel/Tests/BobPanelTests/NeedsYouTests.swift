import XCTest
@testable import BobPanel

final class NeedsYouTests: XCTestCase {
    private func decode<T: Decodable>(_ type: T.Type, _ json: String) throws -> T {
        try JSONDecoder().decode(type, from: Data(json.utf8))
    }

    /// One of each: a permission, a question, a hand-check, a card and a
    /// session that are one subject, a paused project and an entry under no
    /// project's name.
    private func items() throws -> NeedsYou {
        let rows = try [
            #"{"session_id":"perm","project":"magpie"}"#,
            #"{"session_id":"ask","project":"recap","questions":[{"text":"Which one?"}]}"#,
            #"{"session_id":"both","project":"magpie"}"#,
        ].map { SectionRow(agent: try decode(Agent.self, $0), category: .waiting) }
        let prompts = try decode([PermissionPrompt].self,
                                 #"[{"request_id":"r1","session_id":"perm","tool_name":"Bash"}]"#)
        let cards = try decode([BoardCard].self, """
        [{"id":"hand","project":"recap","manual_steps":"look","manual_check_due":true,"created_at":10},
         {"id":"bound","project":"magpie","session_id":"both","needs_you":true,"session_ended_at":500}]
        """)
        let trips = try decode([MergeTrip].self, """
        [{"root":"/p","project":"atlas","tripped_at":600,"line":"Paused."}]
        """)
        let proposals = try decode([SettingProposal].self, """
        [{"id":"x","setting":"sounds","sentence":"Turn sounds off?","asked_at":700}]
        """)
        return NeedsYou.build(rows: rows, prompts: prompts, cards: cards,
                              trips: trips, proposals: proposals)
    }

    func testTheSnapshotHoldsOneEntryForEachSubject() throws {
        let needs = try items()
        XCTAssertEqual(needs.items.map(\.wire.name).sorted(),
                       ["ended_work", "manual_check", "merge_trip", "permission",
                        "question", "setting_proposed"])
        XCTAssertEqual(needs.items.filter { $0.sessionId == "both" }.map(\.cardId), ["bound"])
        XCTAssertEqual(needs.items.filter { $0.project.isEmpty }.count, 1)
    }

    func testEveryNumberComesFromTheOneList() throws {
        let needs = try items()
        XCTAssertEqual(needs.count, needs.items.count)
        XCTAssertEqual(["magpie", "recap", "atlas", ""].reduce(0) { $0 + needs.count(project: $1) },
                       needs.count)
        let tiles = WindowSidebar.tiles(snapshot: Snapshot(), needs: needs, selected: [])
        XCTAssertLessThanOrEqual(tiles.reduce(0) { $0 + $1.needsYou }, needs.count)
    }

    /// The table the daemon and the phone are held to
    /// (`host/tests/fixtures/needs_you_cases.json`), as the panel reads it.
    func testTheListIsTheDaemonsNumberOnTheSharedTable() throws {
        let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .appendingPathComponent("../../../host/tests/fixtures/needs_you_cases.json")
        let cases = try XCTUnwrap(JSONSerialization.jsonObject(
            with: Data(contentsOf: file)) as? [[String: Any]])
        XCTAssertFalse(cases.isEmpty)
        for one in cases {
            let name = one["name"] as? String ?? ""
            var picture = try XCTUnwrap(one["picture"] as? [String: Any])
            var section = try XCTUnwrap(one["expected"] as? [String: Any])
            let keys = section.removeValue(forKey: "keys") as? [String]
            section["available"] = true
            picture["needs_you"] = section
            let snap = try JSONDecoder().decode(
                Snapshot.self, from: JSONSerialization.data(withJSONObject: picture))
            let needs = NeedsYou.build(
                rows: NeedsYou.rows(agents: snap.agents, notified: snap.notifications,
                                    prompts: snap.permissions, answered: [],
                                    mission: snap.mission),
                prompts: snap.permissions, cards: snap.board.cards,
                acks: snap.inbox.acks, fleet: snap.agents, review: snap.review,
                trips: snap.board.mergeTrips, proposals: snap.settingAsks.proposals,
                section: snap.needsYou)
            XCTAssertEqual(needs.items.map(\.target.key), keys, name)
            XCTAssertEqual(Set(needs.items.map(\.id)).count, needs.items.count, name)
            XCTAssertEqual(needs.count, needs.items.count, name)
            XCTAssertEqual(needs.projects.sorted(), needs.items.map(\.project).sorted(), name)
        }
    }

    /// A review's STOP is read on the card; any other stopped run opens its
    /// live agent.
    func testAStoppedReviewOpensItsCard() throws {
        let cards = try decode([BoardCard].self, """
        [{"id":"a","session_id":"w","needs_you":true,"review_verdict":"stop"},
         {"id":"b","session_id":"v","needs_you":true},
         {"id":"c","session_id":"u","decision_due":true,"decision_question":"Which?"},
         {"id":"d","session_id":"t","needs_you":true,"column_name":"done","merge_state":"conflict"},
         {"id":"e","session_id":"r","needs_you":true,"answer_unsent":true},
         {"id":"f","session_id":"q","needs_you":true,"decision_undelivered":"You wrote to the agent yourself, so this answer was not sent."}]
        """)
        let listed = NeedsYou.build(rows: [], prompts: [], cards: cards).items
        XCTAssertEqual(Set(cards.filter { card in
            listed.contains { $0.cardId == card.id && NeedsYou.opensCard($0, card) }
        }.map(\.id)), ["a", "c", "d", "e"])
    }

    func testNextWaitingWalksAndWraps() throws {
        let needs = try items()
        var at: String? = nil
        var walked: [String] = []
        for _ in needs.items {
            at = needs.next(after: at)?.id
            walked.append(at ?? "")
        }
        XCTAssertEqual(walked, needs.items.map(\.id))
        XCTAssertEqual(needs.next(after: at)?.id, needs.items[0].id)
        XCTAssertEqual(needs.next(after: "gone")?.id, needs.items[0].id)
    }

    /// The toolbar's label, the sidebar's rows and the Dashboard's cell say
    /// one number, whichever project is chosen.
    func testTheLabelTheSidebarAndTheDashboardAgree() throws {
        let needs = try items()
        XCTAssertGreaterThan(needs.count, 0)
        var snapshot = Snapshot()
        let projects = """
        [{"name":"magpie","root":"/m"},{"name":"recap","root":"/r"},{"name":"atlas","root":"/p"}]
        """
        snapshot.board.projects = try JSONDecoder().decode([BoardProject].self,
                                                           from: Data(projects.utf8))
        guard case .needsYou(let label) = WindowToolbar.pill(link: .live, needs: needs.count) else {
            return XCTFail("the label does not say somebody waits")
        }
        XCTAssertEqual(label, needs.count)
        XCTAssertEqual(WindowSidebar.waiting(on: .dashboard, needs: needs), label)
        for selected in [Set<String>(), ["magpie"], ["recap", "atlas"]] {
            let tiles = WindowSidebar.tiles(snapshot: snapshot, needs: needs, selected: selected)
            let listed = Set(tiles.map(\.name))
            let unlisted = needs.items.filter { !listed.contains($0.project) }.count
            XCTAssertEqual(tiles.reduce(0) { $0 + $1.needsYou } + unlisted, label)
            let shown = selected.isEmpty ? needs.count
                : DashboardRules.scoped(needs.items, selected: selected).count
            let cell = DashboardDense.cells(
                waiting: shown, elsewhere: needs.count - shown, anyWaiting: true,
                sessions: 0, helpers: 0, review: 0,
                spend: DashboardRules.Spend(value: "-", line: "", bars: []), gauges: [],
                narrowed: !selected.isEmpty)[0]
            XCTAssertEqual(cell.value, "\(label)")
        }
    }
}
