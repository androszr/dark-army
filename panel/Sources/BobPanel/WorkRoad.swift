import Foundation

/// The Dashboard's road: where work waits, stage by stage. The Mac's daemon
/// decides which stage is slowest and says why (`host/dark_army_daemon/
/// work_road.py`); this file decodes it, joins the projects in view and
/// words the figures. The two copies (`panel/Sources/BobPanel/WorkRoad.swift`,
/// `ios/BobPhone/WorkRoad.swift`) are byte-equal from `enum WorkRoad {` down
/// (`test_work_road.py`). In full: `docs/fleet-map-contract.md`, *The road*.
enum WorkRoad {
    // MARK: - the wire

    struct Section: Decodable, Equatable {
        /// False from a Mac that sends no road: the app draws none.
        var available = false
        var projects: [Road] = []

        enum CodingKeys: String, CodingKey { case available, projects }

        init() {}

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            available = c.value(.available, false)
            projects = c.value(.projects, [])
        }
    }

    /// One card at a stage. `since` is when it began to wait there (on main:
    /// when it landed); 0 is unknown.
    struct Row: Decodable, Equatable, Identifiable {
        var id = ""
        var title = ""
        var since: Double = 0
        var line = ""

        enum CodingKeys: String, CodingKey { case id, title, since, line }

        init(id: String, title: String, since: Double = 0, line: String = "") {
            self.id = id
            self.title = title
            self.since = since
            self.line = line
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = c.value(.id, "")
            title = c.value(.title, "")
            since = c.value(.since, 0)
            line = c.value(.line, "")
        }
    }

    /// What the next deploy carries: the Deploy group's own reading. Not
    /// `known` is no answer, and `note` says why; it is never a 0.
    struct Outgoing: Decodable, Equatable {
        var known = false
        var count = 0
        /// Commits that carry no card, and those past the page.
        var other = 0
        var more = 0
        var running = false
        var note = ""
        var cards: [Row] = []
        /// Projects that are not known, "name (why)", once several are joined.
        var unknown: [String] = []

        /// Why it is not known; an older Mac says nothing at all.
        var why: String { note.isEmpty ? "Not known yet" : note }

        enum CodingKeys: String, CodingKey {
            case known, count, other, more, running, note, cards
        }

        init() {}

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            known = c.value(.known, false)
            count = c.value(.count, 0)
            other = c.value(.other, 0)
            more = c.value(.more, 0)
            running = c.value(.running, false)
            note = c.value(.note, "")
            cards = c.value(.cards, [])
        }
    }

    /// A stage's figures. Every stage uses the ones it has.
    struct Stop: Decodable, Equatable {
        var count = 0
        var ready = 0
        var limit = 0
        var hours = 0
        var landed = 0
        var finished = 0
        var held = ""
        /// Queued cards of paused projects, once several are joined.
        var paused = 0
        var cards: [Row] = []
        /// The last stage's.
        var deploy = Outgoing()

        var pausedCards: Int { paused > 0 ? paused : held.isEmpty ? 0 : count }

        enum CodingKeys: String, CodingKey {
            case count, ready, limit, hours, landed, finished, held, cards, deploy
        }

        init() {}

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            count = c.value(.count, 0)
            ready = c.value(.ready, 0)
            limit = c.value(.limit, 0)
            hours = c.value(.hours, 0)
            landed = c.value(.landed, 0)
            finished = c.value(.finished, 0)
            held = c.value(.held, "")
            cards = c.value(.cards, [])
            deploy = c.value(.deploy, Outgoing())
        }
    }

    /// The Mac's one test line, as a project that uses it sees it.
    struct TestLine: Decodable, Equatable {
        var ahead = 0
        var running = false
        var slow = false
        var line = ""

        enum CodingKeys: String, CodingKey { case ahead, running, slow, line }

        init() {}

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            ahead = c.value(.ahead, 0)
            running = c.value(.running, false)
            slow = c.value(.slow, false)
            line = c.value(.line, "")
        }
    }

    struct Road: Decodable, Equatable {
        var project = ""
        /// The slowest stage's word, "" while work flows. Kept as the wire's
        /// own word: a later stage this build does not know outlines nothing.
        var slow = ""
        var title = ""
        var line = ""
        var prep = 0
        var queue = Stop()
        var building = Stop()
        var merge = Stop()
        var main = Stop()
        var tests: TestLine?

        enum CodingKeys: String, CodingKey {
            case project, slow, title, line, prep, queue, building, merge, main, tests
        }

        init() {}

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            project = c.value(.project, "")
            slow = c.value(.slow, "")
            title = c.value(.title, "")
            line = c.value(.line, "")
            prep = c.value(.prep, 0)
            queue = c.value(.queue, Stop())
            building = c.value(.building, Stop())
            merge = c.value(.merge, Stop())
            main = c.value(.main, Stop())
            tests = c.maybe(.tests)
        }
    }

    // MARK: - several projects as one road

    /// The projects in `selected` (all of them when it is empty) as one road:
    /// figures added, cards joined with the longest waiting first (on main:
    /// the newest first), and the headline of the project that is stuck worst.
    static func joined(_ section: Section, selected: Set<String>) -> Road? {
        guard section.available else { return nil }
        let picked = section.projects.filter {
            selected.isEmpty || selected.contains($0.project)
        }
        guard let first = picked.first else { return Road() }
        guard picked.count > 1 else { return first }
        let roads: [Road] = picked.map { road in
            var road = road
            road.queue.paused = road.queue.pausedCards
            if !road.queue.held.isEmpty { road.queue.held = "\(road.project): \(road.queue.held)" }
            return road
        }
        var out = Road()
        out.prep = roads.reduce(0) { $0 + $1.prep }
        out.queue = add(roads.map(\.queue))
        out.building = add(roads.map(\.building))
        out.merge = add(roads.map(\.merge))
        out.main = add(roads.map(\.main))
        // The pile and the pace of all of them, not the slowest one's hours.
        out.merge.hours = out.main.landed > 0
            ? Int((Double(out.merge.count) * 24 / Double(out.main.landed)).rounded()) : 0
        out.main.cards.sort { $0.since > $1.since }
        out.main.deploy = outgoing(roads)
        // One test line for the whole Mac: said once, never added up.
        out.tests = roads.compactMap(\.tests).first
        let stuck = roads.filter { !$0.slow.isEmpty }.sorted {
            let a = rank($0.slow), b = rank($1.slow)
            return a == b ? $0.merge.count > $1.merge.count : a < b
        }
        let said = stuck.first ?? first
        out.slow = said.slow
        out.title = said.title
        out.line = stuck.isEmpty ? said.line : "\(said.project): \(said.line)"
        return out
    }

    /// The known projects added up; every other one is named, never a 0.
    private static func outgoing(_ roads: [Road]) -> Outgoing {
        var out = Outgoing()
        for road in roads {
            let one = road.main.deploy
            out.running = out.running || one.running
            guard one.known else {
                out.unknown.append("\(road.project) (\(one.why))")
                continue
            }
            out.known = true
            out.count += one.count
            out.other += one.other
            out.more += one.more
            out.cards += one.cards
        }
        out.cards.sort(by: waitedLonger)
        return out
    }

    /// Longest waiting first; an unknown start goes last.
    private static func waitedLonger(_ a: Row, _ b: Row) -> Bool {
        (a.since > 0 ? a.since : .infinity) < (b.since > 0 ? b.since : .infinity)
    }

    private static func rank(_ slow: String) -> Int {
        ["merge", "queue", "tests", "building"].firstIndex(of: slow) ?? 9
    }

    private static func add(_ stops: [Stop]) -> Stop {
        var out = Stop()
        for stop in stops {
            out.count += stop.count
            out.ready += stop.ready
            out.limit += stop.limit
            out.landed += stop.landed
            out.finished += stop.finished
            out.paused += stop.paused
            if out.held.isEmpty { out.held = stop.held }
            out.cards += stop.cards
        }
        out.cards.sort(by: waitedLonger)
        return out
    }

    // MARK: - the stages as they are drawn

    enum Stage: String, CaseIterable, Identifiable {
        case prep, queue, building, tests, merge, main

        var id: String { rawValue }

        var name: String {
            switch self {
            case .prep: return "Prep"
            case .queue: return "Queue"
            case .building: return "Building"
            case .tests: return "Tests"
            case .merge: return "Review & merge"
            case .main: return "Ready for deploy"
            }
        }
    }

    /// One stage in words and figures, ready to draw.
    struct Facts: Equatable, Identifiable {
        var stage: Stage
        /// "13", with "of 3" or "in line" after it.
        var figure: String
        var unit = ""
        /// One line under the pile. `warn` draws it in the waiting colour.
        var note = ""
        var warn = false
        /// The stage the headline names.
        var slow = false
        /// Work does not leave this stage: the line after it is broken.
        var stopped = false
        /// One block a waiting card, oldest first.
        var ages: [Age] = []
        /// Cards past `pileCap`, "+4".
        var more = 0
        /// Free places at Building, drawn as empty blocks.
        var free = 0
        var rows: [Row] = []

        var id: String { stage.rawValue }

        /// The whole stage as one sentence for VoiceOver.
        var spoken: String {
            [stage.name, figure == WorkRoad.noFigure ? "not known"
                : unit.isEmpty ? figure : "\(figure) \(unit)", note,
             slow ? "the slowest stage now" : ""]
                .filter { !$0.isEmpty }.joined(separator: ", ")
        }
    }

    /// How long a card has waited, in the three steps the pile is coloured by.
    enum Age: String, Equatable {
        case fresh, waiting, old

        static func of(since: Double, now: Double) -> Age {
            guard since > 0 else { return .fresh }
            let hours = (now - since) / 3600
            return hours >= 10 ? .old : hours >= 4 ? .waiting : .fresh
        }
    }

    /// Drawn where there is no figure to give.
    static let noFigure = "—"
    /// Blocks one stage draws at most.
    static let pileCap = 24
    /// Empty blocks drawn at most; the words count them all.
    static let freeCap = 6

    static func stages(_ road: Road, now: Double) -> [Facts] {
        var out: [Facts] = []
        out.append(Facts(stage: .prep, figure: "\(road.prep)",
                         note: road.prep == 0 ? "No ideas waiting" : "Ideas without a start"))

        let queue = road.queue
        var waits = Facts(stage: .queue, figure: "\(queue.count)")
        if queue.count == 0 {
            waits.note = "Nothing queued"
        } else if queue.pausedCards > 0 {
            waits.stopped = queue.pausedCards >= queue.count
            waits.note = waits.stopped ? "Paused" : "\(queue.pausedCards) paused"
            waits.warn = true
        } else {
            waits.note = queue.ready == queue.count ? "All ready to start"
                : "\(queue.ready) ready, \(queue.count - queue.ready) wait for another card"
        }
        out.append(piled(waits, queue, now: now))

        let building = road.building
        var build = Facts(stage: .building, figure: "\(building.count)",
                          unit: building.limit > 0 ? "of \(building.limit)" : "")
        let free = max(0, building.limit - building.count)
        build.free = min(freeCap, free)
        build.note = building.count == 0 && building.cards.isEmpty ? "Nobody is building"
            : building.limit == 0 ? ""
            : free == 0 ? "Every place is taken"
            : free == 1 ? "1 free place" : "\(free) free places"
        // A card nobody works on takes no place: listed, not drawn as one.
        var worked = building
        worked.cards = Array(building.cards.filter(\.line.isEmpty).prefix(building.count))
        build = piled(build, worked, now: now)
        build.rows = building.cards
        out.append(build)

        if let tests = road.tests {
            out.append(Facts(stage: .tests, figure: "\(tests.ahead)", unit: "in line",
                             note: tests.line, warn: tests.slow,
                             ages: Array(repeating: .fresh, count: min(pileCap, tests.ahead)),
                             more: max(0, tests.ahead - pileCap)))
        }

        let merge = road.merge
        var land = Facts(stage: .merge, figure: "\(merge.count)")
        if let oldest = merge.cards.first(where: { $0.since > 0 }), merge.count > 0 {
            land.note = "Oldest waits \(age(since: oldest.since, now: now))"
            land.warn = Age.of(since: oldest.since, now: now) != .fresh
        } else {
            land.note = merge.count == 0 ? "Nothing waits" : ""
        }
        out.append(piled(land, merge, now: now))

        out.append(readyForDeploy(road.main.deploy, now: now))
        return out.map { fact in
            var fact = fact
            fact.slow = fact.stage.rawValue == road.slow
            return fact
        }
    }

    /// Its note keeps the quiet colour and it is never the slowest stage:
    /// when to deploy is the person's choice, not a jam.
    private static func readyForDeploy(_ deploy: Outgoing, now: Double) -> Facts {
        var facts = Facts(stage: .main, figure: noFigure)
        if deploy.known {
            facts.figure = "\(deploy.count)" + (deploy.more > 0 ? "+" : "")
            var pile = Stop()
            pile.count = deploy.count
            pile.cards = deploy.cards
            facts = piled(facts, pile, now: now)
        }
        if deploy.running {
            facts.note = "A deploy is running"
        } else if !deploy.known {
            facts.note = deploy.why
        } else if let oldest = deploy.cards.first(where: { $0.since > 0 }) {
            facts.note = "Oldest waits \(age(since: oldest.since, now: now))"
        } else if deploy.count == 0, deploy.other > 0 {
            facts.note = deploy.other == 1 ? "No card waits, 1 other commit does"
                : "No card waits, \(deploy.other) other commits do"
        } else if deploy.count == 0, !deploy.unknown.isEmpty {
            facts.note = deploy.unknown.count == 1 ? "1 project not known"
                : "\(deploy.unknown.count) projects not known"
        } else if deploy.count == 0 {
            facts.note = "No card waits"
        }
        return facts
    }

    private static func piled(_ facts: Facts, _ stop: Stop, now: Double) -> Facts {
        var facts = facts
        facts.rows = stop.cards
        let known = stop.cards.map { Age.of(since: $0.since, now: now) }
            .sorted { order($0) < order($1) }
        let blocks = known + Array(repeating: Age.fresh, count: max(0, stop.count - known.count))
        facts.ages = Array(blocks.prefix(pileCap))
        facts.more = max(0, stop.count - pileCap)
        return facts
    }

    private static func order(_ age: Age) -> Int {
        switch age {
        case .old: return 0
        case .waiting: return 1
        case .fresh: return 2
        }
    }

    /// The longer sentence a pressed stage opens with.
    static func detail(_ stage: Stage, road: Road) -> String {
        switch stage {
        case .prep:
            return road.prep == 0 ? "New ideas land here first."
                : "\(cards(road.prep)) in Prep, still to be planned or dropped."
        case .queue:
            if !road.queue.held.isEmpty { return road.queue.held }
            return road.queue.count == 0 ? "Cards you start wait here for a free place."
                : "\(road.queue.ready) of \(road.queue.count) can start as soon as a place is free."
        case .building:
            let idle = road.building.cards.filter { !$0.line.isEmpty }.count
            return road.building.count == 0 && road.building.cards.isEmpty
                ? "No agent is working on a card."
                : "\(cards(road.building.count)) being built"
                    + (road.building.limit > 0 ? ", \(road.building.limit) at most." : ".")
                    + (idle > 0 ? " \(cards(idle)) started, with nobody on \(idle == 1 ? "it" : "them") now." : "")
        case .tests:
            guard let tests = road.tests else { return "" }
            return (tests.running ? "One big test run is going. " : "No big test run is going. ")
                + tests.line + "."
        case .merge:
            if road.merge.count == 0 { return "Finished cards wait here on their way to main." }
            let pace = road.merge.hours > 0
                ? " At today's pace that takes about \(road.merge.hours) h." : ""
            return "\(cards(road.merge.count)) finished, not on main yet." + pace
        case .main:
            return deployDetail(road.main)
        }
    }

    private static func deployDetail(_ main: Stop) -> String {
        let deploy = main.deploy
        var said: [String] = []
        if !deploy.known {
            let why = deploy.unknown.isEmpty ? deploy.why
                : deploy.unknown.joined(separator: ", ")
            said.append("Dark Army cannot tell what waits here: \(why).")
        } else if deploy.count == 0 {
            said.append("No finished card waits for a deploy.")
        } else {
            said.append(deploy.count == 1 ? "1 card is on main and waits for the next deploy."
                : "\(deploy.count) cards are on main and wait for the next deploy.")
        }
        if deploy.running { said.append("A deploy is running.") }
        if deploy.other > 0 {
            said.append(deploy.other == 1 ? "1 commit with no card goes out too."
                : "\(deploy.other) commits with no card go out too.")
        }
        if deploy.more > 0 {
            said.append((deploy.more == 1 ? "1 older commit was" : "\(deploy.more) older commits were")
                + " not looked at, so there may be more cards.")
        }
        if deploy.known, !deploy.unknown.isEmpty {
            said.append("Not counted: \(deploy.unknown.joined(separator: ", ")).")
        }
        said.append("\(cards(main.landed)) reached main and \(main.finished) "
            + (main.finished == 1 ? "was" : "were") + " finished in the last 24 hours.")
        return said.joined(separator: " ")
    }

    private static func cards(_ count: Int) -> String {
        count == 1 ? "1 card" : "\(count) cards"
    }

    /// "8 min", "3 h", "2 days"; "" when unknown.
    static func age(since: Double, now: Double) -> String {
        guard since > 0 else { return "" }
        let minutes = Int(max(0, now - since) / 60)
        if minutes < 60 { return "\(max(1, minutes)) min" }
        let hours = minutes / 60
        if hours < 48 { return "\(hours) h" }
        return "\(hours / 24) days"
    }
}
