import Foundation

/// Everything `PanelView` derives from the fleet's rows and nothing else:
/// the five buckets less Mission Control's, the live rows, each project's
/// live rows in start order, the project tabs and their counts. Pure on the
/// agents and Mission Control's identity, so it is folded once per change of
/// those (`FleetFoldCache`) instead of ~19 times per body
/// (`plans/2026-12-05-panel-redraw-speed.md`, item 3). The filter, the dwell
/// stamps, the prompts and the board stay on the view: they move on their own
/// clocks and are not part of this fold.
struct FleetFold {
    var byCategory: [Category: [SectionRow]] = [:]
    var live: [SectionRow] = []
    var liveProjectNames: [String] = []
    var gridByProject: [String: [SectionRow]] = [:]
    var projectTabs: [ProjectTab] = []
    var tabCounts: [ProjectTab: Int] = [:]

    func rows(_ category: Category) -> [SectionRow] { byCategory[category] ?? [] }

    /// Arrival order: the oldest session first, an undated row last, the
    /// session id breaking ties (see `PanelView.byStart`'s reasoning).
    static func byStart(_ rows: [SectionRow]) -> [SectionRow] {
        let key = { (row: SectionRow) -> Double in
            row.agent.startedAt ?? .greatestFiniteMagnitude
        }
        return rows.sorted { a, b in
            let (ka, kb) = (key(a), key(b))
            return ka != kb ? ka < kb : a.agent.sessionId < b.agent.sessionId
        }
    }

    /// One bucket's rows, less Mission Control's: its session lives in Dark
    /// Army's own checkout and would otherwise be listed as work on that
    /// project — except while it has live helpers and is not waiting, so the
    /// helpers it spawned show on Fleet (`CommRules.staysOffFleet`).
    static func build(agents: Agents, missionSessionId: String,
                      missionTabIds: [String]) -> FleetFold {
        var fold = FleetFold()
        for category in Category.allCases {
            fold.byCategory[category] = category.rows(agents)
                .filter {
                    !CommRules.staysOffFleet(sessionId: $0.sessionId, originBy: $0.originBy,
                                             missionSessionId: missionSessionId,
                                             tabSessionIds: missionTabIds,
                                             helpers: $0.subagents,
                                             waiting: category == .waiting)
                }
                .map { SectionRow(agent: $0, category: category) }
        }
        fold.live = Category.live.flatMap { fold.rows($0) }
        let liveNames = fold.live.map(\.agent.project)
        fold.liveProjectNames = Array(Set(liveNames)).sorted(by: projectNameOrder)
        var byProject: [String: [SectionRow]] = [:]
        for row in fold.live { byProject[row.agent.project, default: []].append(row) }
        fold.gridByProject = byProject.mapValues { byStart($0) }
        fold.projectTabs = projectTabUnion(
            live: liveNames,
            finished: fold.rows(.finished).map(\.agent.project),
            abandoned: fold.rows(.abandoned).map(\.agent.project))
        fold.tabCounts = projectTabCounts(liveNames: liveNames, tabs: fold.projectTabs)
        return fold
    }
}

/// `FleetFold` kept between frames. A plain reference held in `@State`:
/// writing it never redraws anything. The key names everything the fold
/// reads — the five agent buckets, Mission Control's session and its extra
/// tabs; `Array ==` is O(1) for the same buffer, so an unchanged snapshot
/// costs a pointer compare per bucket.
@MainActor
final class FleetFoldCache {
    private struct Key: Equatable {
        var waiting: [Agent]
        var running: [Agent]
        var sleeping: [Agent]
        var finished: [Agent]
        var abandoned: [Agent]
        var mission: String
        var tabs: [String]
    }

    private var key: Key?
    private var fold = FleetFold()
    /// How many times the fold actually ran — read by the tests.
    private(set) var folds = 0

    func fold(agents: Agents, mission: MissionSection) -> FleetFold {
        let tabs = mission.tabs.map(\.sessionId)
        let next = Key(waiting: agents.waiting, running: agents.running,
                       sleeping: agents.sleeping, finished: agents.finished,
                       abandoned: agents.abandoned, mission: mission.sessionId, tabs: tabs)
        if key == next { return fold }
        fold = FleetFold.build(agents: agents, missionSessionId: mission.sessionId,
                               missionTabIds: tabs)
        key = next
        folds += 1
        return fold
    }
}

/// `Board.cardsBySession()` kept between frames, keyed on the cards
/// themselves (`Array ==` is O(1) for the same buffer). A plain reference
/// held in `@State`: writing it never redraws anything.
@MainActor
final class SessionCardCache {
    private var cards: [BoardCard]?
    private var map: [String: BoardCard] = [:]
    /// How many times the map was actually built — read by the tests.
    private(set) var builds = 0

    func map(for board: Board) -> [String: BoardCard] {
        if let cards, cards == board.cards { return map }
        map = board.cardsBySession()
        cards = board.cards
        builds += 1
        return map
    }
}
