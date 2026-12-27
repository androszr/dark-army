import Foundation

/// The `power` section (`BobDaemon.power_snapshot`): the host Mac's battery
/// as `pmset -g batt` reads it. `available` is stated by the daemon; absent
/// decodes false and the dashboard draws no battery figure, as it does for
/// `present == false` (a desktop). The phone's `PowerSection` field for field.
struct PowerSection: Decodable, Equatable {
    var available = false
    var present = false
    var percent: Int? = nil
    var source = ""
    var charge = ""

    enum CodingKeys: String, CodingKey { case available, present, percent, source, charge }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        present = c.value(.present, false)
        percent = c.maybe(.percent)
        source = c.value(.source, "")
        charge = c.value(.charge, "")
    }
}

/// The `vitals` section (`BobDaemon.vitals_snapshot`,
/// `machine_vitals.py`): CPU rounded to 5%, memory to 1%, the internet
/// round trip to 5 ms. A `nil` figure is unmeasured and drawn as a dash,
/// never as zero; `online == false` with `available` means the echo went
/// unanswered.
struct VitalsSection: Decodable, Equatable {
    var available = false
    var cpuPct: Int? = nil
    /// The graphics processor's busy share, rounded to 5%; nil from an
    /// older daemon or a Mac whose driver publishes none.
    var gpuPct: Int? = nil
    var ramPct: Int? = nil
    var pingMs: Int? = nil
    var online = false
    /// Who is using it (`fleet_load.owner_rows`): each session's process
    /// tree and Dark Army's own, heaviest first. Empty from an older daemon.
    var top: [VitalsOwner] = []

    enum CodingKeys: String, CodingKey {
        case available, online, top
        case cpuPct = "cpu_pct"
        case gpuPct = "gpu_pct"
        case ramPct = "ram_pct"
        case pingMs = "ping_ms"
    }

    init() {}

    init(available: Bool, cpuPct: Int?, gpuPct: Int? = nil, ramPct: Int?, pingMs: Int?,
         online: Bool) {
        self.available = available
        self.cpuPct = cpuPct
        self.gpuPct = gpuPct
        self.ramPct = ramPct
        self.pingMs = pingMs
        self.online = online
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        cpuPct = c.maybe(.cpuPct)
        gpuPct = c.maybe(.gpuPct)
        ramPct = c.maybe(.ramPct)
        pingMs = c.maybe(.pingMs)
        online = c.value(.online, false)
        top = c.value(.top, [VitalsOwner.Lossy]()).compactMap(\.value)
    }
}

/// One row of `vitals.top`: a session's process tree (the assistant and
/// everything it ran — builds, tests, `node`) or, with `sessionId` empty,
/// Dark Army's own. `cpuPct` is the share of the whole machine, one
/// decimal, nil before a second reading; `corePct` the same busy time as a
/// percent of one core (`cpu_core_pct`, Activity Monitor's convention —
/// a whole-machine share rounds an ordinary assistant to 0.0 on a many-core
/// Mac); `ramMb` the daemon's per-process memory measure, summed (the smaller
/// of resident size and physical footprint).
struct VitalsOwner: Decodable, Equatable, Identifiable {
    var sessionId = ""
    var cpuPct: Double? = nil
    var corePct: Double? = nil
    var ramMb = 0
    var processes = 0
    var id: String { sessionId }
    var isDarkArmy: Bool { sessionId.isEmpty }

    enum CodingKeys: String, CodingKey {
        case processes
        case sessionId = "session_id"
        case cpuPct = "cpu_pct"
        case corePct = "cpu_core_pct"
        case ramMb = "ram_mb"
    }

    init(sessionId: String, cpuPct: Double?, corePct: Double? = nil,
         ramMb: Int, processes: Int = 1) {
        self.sessionId = sessionId
        self.cpuPct = cpuPct
        self.corePct = corePct
        self.ramMb = ramMb
        self.processes = processes
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sessionId = c.value(.sessionId, "")
        cpuPct = c.maybe(.cpuPct)
        corePct = c.maybe(.corePct)
        ramMb = c.value(.ramMb, 0)
        processes = c.value(.processes, 0)
    }

    /// One ragged row decodes to nil and is dropped, never the section.
    struct Lossy: Decodable {
        let value: VitalsOwner?
        init(from decoder: Decoder) throws { value = try? VitalsOwner(from: decoder) }
    }

    /// "12.5%" / "0.3%" / "—": the CPU share as the box prints it.
    static func cpuText(_ pct: Double?) -> String {
        guard let pct else { return "—" }
        return pct >= 10 ? "\(Int(pct.rounded()))%" : String(format: "%.1f%%", pct)
    }

    /// The row's figure: percent of one core, or the whole-machine share
    /// from a daemon that does not send one yet.
    var rowPct: Double? { corePct ?? cpuPct }

    /// "840 MB" / "2.4 GB": the row's memory (the smaller of resident size and
    /// physical footprint) as the box prints it.
    static func ramText(_ mb: Int) -> String {
        mb >= 1000 ? String(format: "%.1f GB", Double(mb) / 1024) : "\(mb) MB"
    }
}

/// `fleet_figures`: the day's spend across the fleet and the rate now.
/// Every figure optional: absent is "not measured", never $0.
struct FleetFigures: Decodable, Equatable {
    var costUsd: Double? = nil
    var costUsdHour: Double? = nil
    var tokensK: Int? = nil

    enum CodingKeys: String, CodingKey {
        case costUsd = "cost_usd"
        case costUsdHour = "cost_usd_hour"
        case tokensK = "tokens_k"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        costUsd = c.maybe(.costUsd)
        costUsdHour = c.maybe(.costUsdHour)
        tokensK = c.maybe(.tokensK)
    }
}

/// The `spend` section (`spend_today.py`, loopback-only): today's spend
/// priced from every recorded turn at API prices, and the last five local
/// days, oldest first. `available` is stated by the daemon; absent decodes
/// false and the spend tile falls back to `fleet_figures`.
struct SpendSection: Decodable, Equatable {
    struct Day: Decodable, Equatable {
        var day = ""
        var costUsd: Double = 0

        enum CodingKeys: String, CodingKey {
            case day
            case costUsd = "cost_usd"
        }

        init(day: String = "", costUsd: Double = 0) {
            self.day = day
            self.costUsd = costUsd
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            day = c.value(.day, "")
            costUsd = c.value(.costUsd, 0)
        }
    }

    var available = false
    /// Nil when today has turns but none could be priced.
    var todayUsd: Double? = nil
    var todayTurns = 0
    var days: [Day] = []
    var priced = ""
    /// Today's records are still being read: the figure can still rise.
    var counting = false

    enum CodingKeys: String, CodingKey {
        case available, days, priced, counting
        case todayUsd = "today_usd"
        case todayTurns = "today_turns"
    }

    init() {}

    init(available: Bool, todayUsd: Double?, todayTurns: Int, days: [Day]) {
        self.available = available
        self.todayUsd = todayUsd
        self.todayTurns = todayTurns
        self.days = days
        self.priced = "api"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        todayUsd = c.maybe(.todayUsd)
        todayTurns = c.value(.todayTurns, 0)
        days = c.value(.days, [])
        counting = c.value(.counting, false)
        priced = c.value(.priced, "")
    }
}

/// `GET /api/vitals-history` (`machine_vitals.VitalsHistory`): the last
/// hour of readings, oldest first, one per `interval_s`. Loopback-only. The
/// daemon keeps it across a restart (`dashboard_memory.py`).
struct VitalsHistory: Decodable, Equatable {
    struct Sample: Decodable, Equatable {
        var ts: Double = 0
        var cpuPct: Int? = nil
        var gpuPct: Int? = nil
        var ramPct: Int? = nil
        var pingMs: Int? = nil
        var online = false
        /// The battery, when the Mac has one.
        var percent: Int? = nil
        /// `ac` or `battery`; `""` on a desktop.
        var source = ""
        /// The hottest chip sensor in °C, when it could be read.
        var chipC: Int? = nil
        /// Each fan in rpm, 0 for a stopped one; empty without fans.
        var fanRpm: [Int?] = []

        enum CodingKeys: String, CodingKey {
            case ts, online, percent, source
            case cpuPct = "cpu_pct"
            case gpuPct = "gpu_pct"
            case ramPct = "ram_pct"
            case pingMs = "ping_ms"
            case chipC = "chip_c"
            case fanRpm = "fan_rpm"
        }

        init(ts: Double, cpuPct: Int? = nil, gpuPct: Int? = nil, ramPct: Int? = nil,
             pingMs: Int? = nil, online: Bool = true, percent: Int? = nil,
             source: String = "", chipC: Int? = nil, fanRpm: [Int?] = []) {
            self.ts = ts
            self.cpuPct = cpuPct
            self.gpuPct = gpuPct
            self.ramPct = ramPct
            self.pingMs = pingMs
            self.online = online
            self.percent = percent
            self.source = source
            self.chipC = chipC
            self.fanRpm = fanRpm
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            ts = c.value(.ts, 0)
            cpuPct = c.maybe(.cpuPct)
            gpuPct = c.maybe(.gpuPct)
            ramPct = c.maybe(.ramPct)
            pingMs = c.maybe(.pingMs)
            online = c.value(.online, false)
            percent = c.maybe(.percent)
            source = c.value(.source, "")
            chipC = c.maybe(.chipC)
            fanRpm = c.value(.fanRpm, [])
        }
    }

    var intervalS: Double = 15
    var samples: [Sample] = []

    enum CodingKeys: String, CodingKey {
        case samples
        case intervalS = "interval_s"
    }

    init(intervalS: Double = 15, samples: [Sample] = []) {
        self.intervalS = intervalS
        self.samples = samples
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        intervalS = c.value(.intervalS, 15)
        samples = c.value(.samples, [])
    }
}

/// The dashboard's rules, Foundation-only so a test can table them. The
/// view draws these and decides none of them.
enum DashboardRules {
    /// The dashboard Map's rows: the live agents of the projects chosen on the
    /// rail (none chosen is every project), then Lead Agents' live rows, which
    /// belong to no project, and every finished one, sorted together by start
    /// so a Lead keeps its place when it finishes. `FleetMap.mapRows` keeps a
    /// finished row only while its tab is open.
    static func mapRows(live: [SectionRow], missions: [SectionRow], selected: Set<String>,
                        finished: [Agent], mission: MissionSection) -> [SectionRow] {
        let project = FleetFold.byStart(scoped(live, selected: selected))
        let upper = FleetFold.byStart(
            missions + finished.map { SectionRow(agent: $0, category: .finished) })
        return FleetMap.mapRows(project + upper,
                                sessionId: { $0.agent.sessionId },
                                originBy: { $0.agent.originBy },
                                category: { $0.category },
                                mission: mission)
    }

    /// The projects the Map's board strip counts: the chosen ones, else every
    /// named one on the board.
    static func mapProjects(_ cards: [BoardCard], selected: Set<String>) -> [String] {
        (selected.isEmpty ? Set(cards.map(\.project).filter { !$0.isEmpty }) : selected).sorted()
    }

    /// One meter on the machine strip.
    struct Gauge: Equatable {
        let label: String
        let value: String
        /// 0…1 for the bar; nil draws no bar (unmeasured, or ping).
        let fill: Double?
        /// The reading is high enough to colour (CPU/RAM ≥ 85%, ping
        /// ≥ 200 ms or offline, battery ≤ 15% and not on power).
        let hot: Bool
    }

    /// CPU, GPU, memory, internet and battery, in that order. Unmeasured is
    /// a dash; an older daemon (`available` false) draws no gauges at all.
    static func gauges(vitals: VitalsSection, power: PowerSection) -> [Gauge] {
        var out: [Gauge] = []
        if vitals.available {
            out.append(percentGauge("cpu", vitals.cpuPct))
            out.append(percentGauge("gpu", vitals.gpuPct))
            out.append(percentGauge("ram", vitals.ramPct))
            if let ms = vitals.pingMs {
                out.append(Gauge(label: "net", value: "\(ms) ms", fill: nil, hot: ms >= 200))
            } else {
                out.append(Gauge(label: "net", value: "offline", fill: nil, hot: true))
            }
        }
        if power.available, power.present, let pct = power.percent {
            let plugged = power.source == "ac"
            let word = plugged ? (power.charge == "charging" ? " ⚡︎" : " ac") : ""
            out.append(Gauge(label: "bat", value: "\(pct)%" + word,
                             fill: Double(pct) / 100, hot: !plugged && pct <= 15))
        }
        return out
    }

    private static func percentGauge(_ label: String, _ pct: Int?) -> Gauge {
        guard let pct else { return Gauge(label: label, value: "—", fill: nil, hot: false) }
        return Gauge(label: label, value: "\(pct)%", fill: Double(pct) / 100, hot: pct >= 85)
    }

    /// One pipeline stage: its column ids on the wire, its word and count.
    struct Stage: Equatable {
        let column: String
        let name: String
        /// Cards in the open projects (`open_counts`), else every card.
        let count: Int
        /// Amber: work is stuck here waiting on a person, or nothing at all
        /// is running while planned work waits.
        let warn: Bool
        let note: String
        /// "+N in closed projects", or nil when nothing is hidden.
        let closed: String?
    }

    /// The board's counts by column from the cards themselves — the
    /// fallback for a board that publishes no `counts`. `ready` is
    /// Backlog's older id (`Board.todoCount`'s rule).
    static func columnCounts(_ columns: [String]) -> [String: Int] {
        var counts: [String: Int] = [:]
        for column in columns {
            counts[column == "ready" ? "backlog" : column, default: 0] += 1
        }
        return counts
    }

    /// Prep → Backlog → In progress → Done. The figure is the open
    /// projects' count (`open_counts`) when the daemon sends one that is
    /// not empty — empty means no window is open, which counts everything —
    /// else every card (`counts`). `working` is the fleet's working
    /// sessions: with no card running they are work off the board, not an
    /// idle pipeline.
    ///
    /// Then the road's last two stages (docs/deploy.md): **Deploy**, the
    /// cards merged but not yet on the remote, and **Live**, the cards on
    /// the remote this week. `liveDone` — the Done cards that moved on to
    /// Live — is taken off Done, as the board's Done heading does.
    static func stages(counts: [String: Int], openCounts: [String: Int]?,
                       working: Int, deploy: Int = 0, live: Int = 0,
                       liveDone: Int = 0, queued: Int = 0) -> [Stage] {
        let shown = (openCounts?.isEmpty == false) ? openCounts! : counts
        func value(_ table: [String: Int], _ column: String) -> Int {
            if column == "backlog" { return table["backlog"] ?? table["ready"] ?? 0 }
            if column == "done" { return max(0, (table["done"] ?? 0) - max(0, liveDone)) }
            return table[column] ?? 0
        }
        func closed(_ column: String) -> String? {
            let hidden = value(counts, column) - value(shown, column)
            return hidden > 0 ? "+\(hidden) in closed projects" : nil
        }
        let prep = value(shown, "prep")
        let backlog = value(shown, "backlog")
        let running = value(shown, "in_progress")
        let done = value(shown, "done")
        let inProgress: (warn: Bool, note: String)
        if running > 0 {
            inProgress = (false, "assistants on cards")
        } else if working > 0 {
            inProgress = (false, working == 1 ? "1 session working off the board"
                                              : "\(working) sessions working off the board")
        } else if backlog > 0 {
            inProgress = (true, "idle while Backlog waits")
        } else {
            inProgress = (false, "nothing running")
        }
        return [
            Stage(column: "prep", name: "Prep", count: prep, warn: false,
                  note: "to refine into a plan", closed: closed("prep")),
            Stage(column: "backlog", name: "Backlog", count: backlog, warn: false,
                  note: queued > 0 ? "planned, \(queued) of them queued"
                                  : "planned, ready to START",
                  closed: closed("backlog")),
            Stage(column: "in_progress", name: "In progress", count: running,
                  warn: inProgress.warn, note: inProgress.note,
                  closed: closed("in_progress")),
            Stage(column: "done", name: "Done", count: done, warn: done > 0,
                  note: done > 0 ? "awaiting your review" : "nothing to review",
                  closed: closed("done")),
            Stage(column: "deploy", name: "Deploy", count: max(0, deploy), warn: false,
                  note: deploy > 0 ? "merged, not yet on the remote" : "nothing to push",
                  closed: nil),
            Stage(column: "live", name: "Live", count: max(0, live), warn: false,
                  note: "on the remote this week", closed: nil),
        ]
    }

    /// How a box's circled icon is inked: amber when the box warns, dim on
    /// a neutral fill when it has nothing to show, phosphor otherwise.
    enum IconTone: Equatable { case normal, warn, empty }

    static func tone(warn: Bool, empty: Bool) -> IconTone {
        warn ? .warn : empty ? .empty : .normal
    }

    /// One Lead Agents session on the dashboard's Lead Agents panel:
    /// which tab it is and, in one sentence, what it is on.
    struct MissionLine: Equatable {
        let tab: String
        let line: String
    }

    /// The Lead Agents panel's heading count: "1 active", "3 active",
    /// "none open".
    static func missionCount(_ n: Int) -> String {
        n == 0 ? "none open" : "\(n) active"
    }

    /// What a Lead Agents session is on, in one sentence: its title with
    /// the `[Lead]:` prefix the title hook adds taken off, else its live
    /// activity, else a plain "waiting for a message". Read off the row the
    /// daemon published — never composed from the transcript here.
    static func missionLine(title: String, activity: String) -> String {
        var text = title.trimmingCharacters(in: .whitespaces)
        for prefix in ["[Lead]:", "[Lead]", "[MC]:", "[MC]"] where text.hasPrefix(prefix) {
            text = String(text.dropFirst(prefix.count)).trimmingCharacters(in: .whitespaces)
            break
        }
        // `LA Alpha: what it is on` (or a bare `LA Alpha`): the daemon's own
        // name for the tab (`mission.row_name`). The tab is shown beside the
        // line, so the face comes off; a bare one says nothing yet.
        if text.hasPrefix("LA ") {
            let rest = text.dropFirst(3)
            if let colon = rest.firstIndex(of: ":"), !rest[..<colon].contains(" ") {
                text = String(rest[rest.index(after: colon)...])
                    .trimmingCharacters(in: .whitespaces)
            } else if !rest.contains(" ") {
                text = ""
            }
        }
        if text.isEmpty || text == "Lead Agents" || text == "Lead Agents - Ready" {
            return activity == "busy" ? "working on a request" : "waiting for a message"
        }
        return text
    }

    /// The tab a Lead Agents session sits in: the main terminal (its
    /// person-given name, else "main"), or an extra tab (its name, else
    /// "tab N" counted from 2 in the order the Comm tab's + opened them).
    static func missionTab(sessionId: String, mainSessionId: String,
                           mainName: String, tabs: [MissionTab]) -> String {
        if sessionId == mainSessionId { return mainName.isEmpty ? "main" : mainName }
        if let i = tabs.firstIndex(where: { $0.sessionId == sessionId }) {
            return tabs[i].name.isEmpty ? "tab \(i + 2)" : tabs[i].name
        }
        return "tab"
    }

    /// Sessions working, from the live-fleet rows' categories — the rows the
    /// dashboard lists, Lead Agents already left out.
    static func workingCount(_ categories: [Category]) -> Int {
        categories.filter { $0 == .running }.count
    }

    /// Working agents plus every live row's helpers — the one working
    /// number (`Counts.workingWithHelpers`), for a scoped list of rows.
    static func workingCount(_ categories: [Category], helpers: [Int]) -> Int {
        workingCount(categories) + helpers.reduce(0) { $0 + max(0, $1) }
    }

    /// The working tile's line: "1 helper · 2 idle", "3 helpers · 0 idle".
    /// `helpers` nil drops that half ("2 idle"): the helper count has no
    /// project on the wire, so a narrowed dashboard cannot say it.
    static func workingLine(helpers: Int?, idle: Int) -> String {
        guard let helpers else { return "\(idle) idle" }
        guard helpers > 0 else { return "\(idle) idle" }
        return (helpers == 1 ? "incl. 1 helper" : "incl. \(helpers) helpers") + " · \(idle) idle"
    }

    /// The working tile's line with Lead Agents in it: "incl. 1 MC ·
    /// 3 helpers · 1 idle". `missions` is Lead Agents' working sessions,
    /// `helpers` every counted row's live subagents (the fleet's and
    /// Lead Agents'); a zero half is left out.
    static func workingLine(missions: Int, helpers: Int, idle: Int) -> String {
        var parts: [String] = []
        if missions > 0 { parts.append("\(missions) MC") }
        if helpers > 0 { parts.append(helpers == 1 ? "1 helper" : "\(helpers) helpers") }
        let lead = parts.isEmpty ? "" : "incl. " + parts.joined(separator: " · ") + " · "
        return lead + "\(max(0, idle)) idle"
    }

    // MARK: - the project rail's scope

    /// Whether a thing of `project` is shown under the rail's choice: the
    /// same sentence as `BoardState.showsProject` and
    /// `ProjectRailRules.terminalsInScope` — nothing chosen shows everything,
    /// so a nameless row is in scope only under All.
    static func inScope(_ project: String, selected: Set<String>) -> Bool {
        selected.isEmpty || selected.contains(project)
    }

    /// Needs you under the rail's choice, order kept.
    static func scoped(_ items: [InboxItem], selected: Set<String>) -> [InboxItem] {
        items.filter { inScope($0.project, selected: selected) }
    }

    /// The live fleet under the rail's choice, on the row's agent's project,
    /// order kept.
    static func scoped(_ rows: [SectionRow], selected: Set<String>) -> [SectionRow] {
        rows.filter { inScope($0.agent.project, selected: selected) }
    }

    /// The resources rows under the rail's choice, order kept: every row
    /// under All; under a choice only the chosen projects' own sessions.
    /// Dark Army itself and Lead Agents are nobody's project, so a choice
    /// drops them — the working tile's rule. `projects` maps a session to its
    /// agent's project; a session it lacks has ended and belongs to none.
    static func scopedOwners(_ owners: [VitalsOwner], selected: Set<String>,
                             projects: [String: String],
                             missions: Set<String>) -> [VitalsOwner] {
        guard !selected.isEmpty else { return owners }
        return owners.filter { owner in
            guard !owner.isDarkArmy, !missions.contains(owner.sessionId),
                  let project = projects[owner.sessionId] else { return false }
            return selected.contains(project)
        }
    }

    /// The board's cards under the rail's choice, order kept.
    static func scoped(_ cards: [BoardCard], selected: Set<String>) -> [BoardCard] {
        cards.filter { inScope($0.project, selected: selected) }
    }

    /// The pipeline's counts under a scope: counted from the cards the panel
    /// holds, by the daemon's own column (`columnCounts`). `counts` and
    /// `open_counts` have no project dimension, so they are never summed.
    static func scopedCounts(cards: [BoardCard], selected: Set<String>) -> [String: Int] {
        columnCounts(scoped(cards, selected: selected).map(\.column))
    }

    /// What the rail's choice is called: "All projects" when nothing (or
    /// every listed name) is chosen, the one name, else "N projects" —
    /// counting the chosen names, not the listed ones, so a stale tick is
    /// still counted.
    static func scopeLabel(selected: Set<String>, allNames: [String]) -> String {
        if projectFilterShowsAll(selected: selected, allNames: allNames) { return "All projects" }
        if selected.count == 1, let only = selected.first {
            return projectFilterDisplayName(only)
        }
        return "\(selected.count) projects"
    }

    /// The line under a narrowed Decide now: how many wait outside the
    /// scope. Nil when none do — nothing waiting is ever hidden silently.
    static func elsewhere(total: Int, shown: Int) -> String? {
        let hidden = total - shown
        guard hidden > 0 else { return nil }
        return hidden == 1 ? "1 more waiting in another project"
                           : "\(hidden) more waiting in other projects"
    }

    /// How many of a list's rows to draw and how many are left over: the
    /// first `cap`, or every row once expanded. `more` is what the foot
    /// line offers to show.
    static func shown(count: Int, cap: Int, expanded: Bool) -> (rows: Int, more: Int) {
        let total = max(0, count)
        if expanded || total <= cap { return (total, 0) }
        return (max(0, cap), total - max(0, cap))
    }

    /// The spend tile: its figure, its line and the five-day bars.
    struct Spend: Equatable {
        let value: String
        let line: String
        /// The last five local days, oldest first; empty draws no sparkline.
        let bars: [Double]
        /// Not today's figure: nothing has been composed for today.
        var live = false
        /// Nothing measured: the tile is drawn as empty.
        var empty: Bool { value == "—" }
    }

    /// Dollars as the tile shows them: whole from $100, cents below.
    static func money(_ usd: Double) -> String {
        usd >= 100 ? "$" + String(Int(usd.rounded())) : String(format: "$%.2f", usd)
    }

    /// A turn count as "820 turns" or "7.3k turns".
    static func turns(_ n: Int) -> String {
        n >= 1000 ? String(format: "%.1fk turns", Double(n) / 1000) : "\(n) turns"
    }

    /// Today's spend at API prices (`spend`), with the five-day sparkline.
    /// Never the live fleet's running total (`fleet_figures`): that is a
    /// different figure, and larger, so without today's the tile is a dash.
    static func spend(_: FleetFigures, section: SpendSection = SpendSection()) -> Spend {
        guard section.available else {
            return Spend(value: "—", line: "still counting", bars: [], live: true)
        }
        let bars = section.days.map(\.costUsd)
        guard let today = section.todayUsd else {
            let line = section.counting ? "still counting"
                : "not priced · " + turns(section.todayTurns)
            return Spend(value: "—", line: line, bars: bars)
        }
        let line = section.counting ? "still counting"
            : "API-priced · " + turns(section.todayTurns)
        return Spend(value: money(today), line: line, bars: bars)
    }
}

/// The machine panel's rules ("machine · last hour"): the series out of
/// `VitalsHistory`, their notes, the threshold split and the offline gaps.
/// Foundation-only, tabled in `DashboardRulesTests`; `MachineChart` draws
/// them and decides none.
enum MachineChartRules {
    /// CPU and memory above this are drawn amber, under a dashed line.
    static let threshold: Double = 85
    /// How far back the charts reach, in seconds.
    static let window: Double = 3600

    /// A point in chart space: `x` 0…1 across the hour, `y` the reading.
    struct Point: Equatable {
        let x: Double
        let y: Double
    }

    /// One small chart.
    struct Series: Equatable {
        let label: String
        /// The newest reading in words; "—" when unmeasured.
        let now: String
        /// The dim note on the right: "peak 92%", "low 81% · on power".
        let note: String
        /// The unbroken stretches of the line, oldest first.
        let runs: [[Point]]
        /// The y value at the top of the chart.
        let top: Double
        /// The dashed line, or nil for none.
        let threshold: Double?
        /// The offline stretches as x ranges, drawn as gaps.
        let gaps: [ClosedRange<Double>]
        /// What VoiceOver calls it, where the label alone is not enough.
        var spokenName: String? = nil
        var spoken: String { spokenName ?? label }
    }

    static let chipLabel = "chip (hottest)"

    /// The two columns: the chip's side and the rest. Fixed, so a row never
    /// changes sides.
    static func columns(_ series: [Series]) -> (left: [Series], right: [Series]) {
        let chipSide: Set<String> = ["cpu", "gpu", "ram", chipLabel]
        return (series.filter { chipSide.contains($0.label) },
                series.filter { !chipSide.contains($0.label) })
    }

    /// Fewer than two samples: the panel says it is collecting instead.
    static func collecting(_ history: VitalsHistory) -> Bool {
        history.samples.count < 2
    }

    /// CPU, GPU, memory, the internet round trip, the battery, the hottest
    /// chip sensor and then one per fan, in that order.
    static func series(_ history: VitalsHistory) -> [Series] {
        let samples = history.samples
        guard let last = samples.last?.ts else { return [] }
        let start = last - window
        let x = { (ts: Double) in max(0, min(1, (ts - start) / window)) }
        // A missed reading longer than this breaks the line (the Mac slept).
        let breakAfter = max(history.intervalS, 1) * 3
        let cpu = samples.map { $0.cpuPct.map(Double.init) }
        let gpu = samples.map { $0.gpuPct.map(Double.init) }
        let ram = samples.map { $0.ramPct.map(Double.init) }
        let net = samples.map { $0.online ? $0.pingMs.map(Double.init) : nil }
        let bat = samples.map { $0.percent.map(Double.init) }
        let ts = samples.map(\.ts)
        let offlineCount = samples.filter { !$0.online }.count
        let offlineMinutes = Int((Double(offlineCount) * history.intervalS / 60).rounded())
        let netPeak = net.compactMap { $0 }.max()
        var netNote = netPeak.map { "peak \(Int($0)) ms" } ?? "no answer"
        if offlineCount > 0 {
            netNote += " · offline \(max(1, offlineMinutes))m"
        }
        let newest = samples[samples.count - 1]
        var out = [
            Series(label: "cpu", now: percent(newest.cpuPct), note: peakNote(cpu, unit: "%"),
                   runs: runs(cpu, ts: ts, x: x, breakAfter: breakAfter), top: 100,
                   threshold: threshold, gaps: []),
            Series(label: "gpu", now: percent(newest.gpuPct), note: peakNote(gpu, unit: "%"),
                   runs: runs(gpu, ts: ts, x: x, breakAfter: breakAfter), top: 100,
                   threshold: threshold, gaps: []),
            Series(label: "ram", now: percent(newest.ramPct), note: peakNote(ram, unit: "%"),
                   runs: runs(ram, ts: ts, x: x, breakAfter: breakAfter), top: 100,
                   threshold: threshold, gaps: []),
            Series(label: "net round trip",
                   now: newest.online ? newest.pingMs.map { "\($0) ms" } ?? "—" : "offline",
                   note: netNote,
                   runs: runs(net, ts: ts, x: x, breakAfter: breakAfter),
                   top: max(50, (netPeak ?? 0) * 1.1), threshold: nil,
                   gaps: offlineGaps(samples, x: x, interval: history.intervalS)),
            Series(label: "battery", now: percent(newest.percent),
                   note: batteryNote(samples),
                   runs: runs(bat, ts: ts, x: x, breakAfter: breakAfter), top: 100,
                   threshold: nil, gaps: []),
        ]
        let chip = samples.map { $0.chipC.map(Double.init) }
        out.append(Series(
            label: chipLabel, now: newest.chipC.map { "\($0) °C" } ?? "—",
            note: peakNote(chip, unit: " °C"),
            runs: runs(chip, ts: ts, x: x, breakAfter: breakAfter), top: 110,
            threshold: nil, gaps: [], spokenName: "hottest chip sensor"))
        // As many rows as the most fans any sample reported, so a missed
        // reading is a dash and a Mac without fans has no row.
        for fan in 0..<(samples.map(\.fanRpm.count).max() ?? 0) {
            let speeds = samples.map { sample in
                fan < sample.fanRpm.count ? sample.fanRpm[fan].map(Double.init) : nil
            }
            let peak = speeds.compactMap { $0 }.max() ?? 0
            let now = speeds[speeds.count - 1].map { $0 == 0 ? "off" : "\(Int($0)) rpm" } ?? "—"
            out.append(Series(
                label: "fan \(fan + 1)", now: now, note: peakNote(speeds, unit: " rpm"),
                runs: runs(speeds, ts: ts, x: x, breakAfter: breakAfter),
                top: max(1000, peak * 1.1), threshold: nil, gaps: []))
        }
        return out
    }

    private static func percent(_ value: Int?) -> String {
        value.map { "\($0)%" } ?? "—"
    }

    /// "peak 92%" — the highest reading of the hour; "—" when there is none.
    static func peakNote(_ values: [Double?], unit: String) -> String {
        guard let peak = values.compactMap({ $0 }).max() else { return "—" }
        return "peak \(Int(peak))\(unit)"
    }

    /// "low 81% · on power" / "low 40% · on battery"; "no battery" on a
    /// desktop. The source is the newest sample's.
    static func batteryNote(_ samples: [VitalsHistory.Sample]) -> String {
        guard let low = samples.compactMap(\.percent).min() else { return "no battery" }
        let source = samples.last?.source ?? ""
        let word = source == "ac" ? " · on power" : source == "battery" ? " · on battery" : ""
        return "low \(low)%" + word
    }

    /// The unbroken stretches of a series: a `nil` reading (offline, or
    /// unmeasured) or a missed stretch longer than `breakAfter` seconds
    /// ends one.
    static func runs(_ values: [Double?], ts: [Double], x: (Double) -> Double,
                     breakAfter: Double) -> [[Point]] {
        var out: [[Point]] = []
        var current: [Point] = []
        var lastTs: Double? = nil
        for (i, value) in values.enumerated() {
            let t = i < ts.count ? ts[i] : 0
            if let lastTs, t - lastTs > breakAfter, !current.isEmpty {
                out.append(current)
                current = []
            }
            if let value {
                current.append(Point(x: x(t), y: value))
                lastTs = t
            } else {
                if !current.isEmpty { out.append(current) }
                current = []
                lastTs = nil
            }
        }
        if !current.isEmpty { out.append(current) }
        return out
    }

    /// The stretches with no answer, as x ranges: each run of offline
    /// samples, widened by half an interval either side so one missed echo
    /// still shows.
    static func offlineGaps(_ samples: [VitalsHistory.Sample], x: (Double) -> Double,
                            interval: Double) -> [ClosedRange<Double>] {
        var out: [ClosedRange<Double>] = []
        var from: Double? = nil
        var to: Double = 0
        for sample in samples {
            if !sample.online {
                if from == nil { from = sample.ts }
                to = sample.ts
            } else if let start = from {
                out.append(x(start - interval / 2)...x(to + interval / 2))
                from = nil
            }
        }
        if let start = from {
            out.append(x(start - interval / 2)...x(to))
        }
        return out
    }

    /// The parts of one run above `threshold`, each a polyline that starts
    /// and ends on the threshold where the line crosses it — drawn amber
    /// over the green line.
    static func above(_ run: [Point], threshold: Double) -> [[Point]] {
        var out: [[Point]] = []
        var current: [Point] = []
        for (i, point) in run.enumerated() {
            if i > 0 {
                let prev = run[i - 1]
                let crosses = (prev.y - threshold) * (point.y - threshold) < 0
                if crosses {
                    let t = (threshold - prev.y) / (point.y - prev.y)
                    let cross = Point(x: prev.x + t * (point.x - prev.x), y: threshold)
                    if prev.y > threshold {
                        current.append(cross)
                        if current.count > 1 { out.append(current) }
                        current = []
                    } else {
                        current = [cross]
                    }
                }
            }
            if point.y >= threshold { current.append(point) }
        }
        if current.count > 1 { out.append(current) }
        return out
    }
}

/// The dashboard's card-derived figures — the pipeline's stages and the
/// session → card map the live fleet's estimate rings read — worked out
/// once per change of their inputs, not on every body evaluation. The
/// dashboard's body runs on every publish of the client (each state frame,
/// the usage poll, a visibility flip), and these walk every card the panel
/// holds, Done archive included. The answers are `DashboardRules.stages`'
/// and `Board.cardsBySession`'s own; only when they are asked changes.
///
/// The cards are recognised by their storage, not compared element by
/// element: the cache holds the array it last saw, so that storage cannot
/// be freed and reused, and any change to the cards — a new frame, a delta
/// spliced in, the Done archive — arrives as different storage.
final class DashboardCardCache {
    private var held: [BoardCard] = []
    private var stagesKey: StagesKey?
    private var stagesValue: [DashboardRules.Stage] = []
    private var sessions: [String: BoardCard]?
    /// How many times each answer was actually worked out — read by tests.
    private(set) var stageBuilds = 0
    private(set) var mapBuilds = 0

    /// Everything `stages` reads besides the cards themselves.
    private struct StagesKey: Equatable {
        let scope: Set<String>
        let counts: [String: Int]
        let openCounts: [String: Int]?
        let working: Int
        let deploy: Int
        let live: Int
        let liveDone: Int
        let offDone: [String]
    }

    /// Same storage and so the same cards.
    static func sameCards(_ a: [BoardCard], _ b: [BoardCard]) -> Bool {
        guard a.count == b.count else { return false }
        if a.isEmpty { return true }
        return a.withUnsafeBufferPointer { pa in
            b.withUnsafeBufferPointer { pb in pa.baseAddress == pb.baseAddress }
        }
    }

    private func adopt(_ cards: [BoardCard]) {
        guard !Self.sameCards(held, cards) else { return }
        held = cards
        stagesKey = nil
        sessions = nil
    }

    /// The pipeline under the rail's choice. All: today's store-wide
    /// counts, untouched. A scope: counted from the scoped cards the panel
    /// holds (`done=review`, so Done there means "awaiting review"), the
    /// Live cards taken off Done by id. `working` is the fleet's count, and
    /// `scopedWorking` the scoped rows' count.
    func stages(board: Board, scope: Set<String>, working: Int,
                scopedWorking: Int) -> [DashboardRules.Stage] {
        adopt(board.cards)
        let key: StagesKey
        if scope.isEmpty {
            key = StagesKey(scope: scope, counts: board.counts, openCounts: board.openCounts,
                            working: working,
                            deploy: board.deploy.projects.reduce(0) { $0 + $1.cards.count },
                            live: board.live.cards.count,
                            liveDone: board.live.doneRecorded, offDone: [])
        } else {
            let deployed = board.deploy.projects
                .filter { DashboardRules.inScope($0.project, selected: scope) }
            key = StagesKey(scope: scope, counts: [:], openCounts: nil,
                            working: scopedWorking,
                            deploy: deployed.reduce(0) { $0 + $1.cards.count },
                            live: board.live.cards
                                .filter { DashboardRules.inScope($0.project, selected: scope) }.count,
                            liveDone: 0, offDone: board.live.offDone)
        }
        if key == stagesKey { return stagesValue }
        let cards = board.cards
        // The queued cards among the ones Backlog's figure counts.
        let open = board.openCounts?.isEmpty == false
            ? Set(board.openProjectNames) : nil
        let queued = cards.filter { card in
            card.isQueued && card.column == "backlog"
                && (scope.isEmpty ? open?.contains(card.project) ?? true
                                  : DashboardRules.inScope(card.project, selected: scope))
        }.count
        if scope.isEmpty {
            stagesValue = DashboardRules.stages(
                counts: key.counts.isEmpty
                    ? DashboardRules.columnCounts(cards.map(\.column)) : key.counts,
                openCounts: key.openCounts,
                working: key.working,
                deploy: key.deploy,
                live: key.live,
                liveDone: key.liveDone,
                queued: queued)
        } else {
            let offDone = Set(key.offDone)
            stagesValue = DashboardRules.stages(
                counts: DashboardRules.scopedCounts(
                    cards: cards.filter { !offDone.contains($0.id) }, selected: scope),
                openCounts: nil,
                working: key.working,
                deploy: key.deploy,
                live: key.live,
                queued: queued)
        }
        stagesKey = key
        stageBuilds += 1
        return stagesValue
    }

    /// `board.card(forSession:)`, answered from one map built per change of
    /// the cards (`Board.cardsBySession`, the same rule).
    func card(forSession id: String, board: Board) -> BoardCard? {
        guard !id.isEmpty else { return nil }
        adopt(board.cards)
        if let sessions { return sessions[id] }
        let built = board.cardsBySession()
        sessions = built
        mapBuilds += 1
        return built[id]
    }
}

// MARK: - The local model (`docs/local-model.md`)

/// The `local_model` section of `/api/state`: Ollama on this Mac, the model
/// loaded and the figures of what ran on it. **The daemon composes every
/// word** (`local_models.compose_section`); the panel draws them and adds,
/// averages and prices nothing. Every key decodes through `c.value` /
/// `c.maybe`, so an older daemon, an empty object or one missing key never
/// blanks the page — `state == ""` is "no section" and the dashboard draws no
/// box.
struct LocalModelSection: Decodable, Equatable {
    /// One block of figures — today's or the last thirty days'.
    struct Figures: Decodable, Equatable {
        var sessions = 0
        var cardRuns = 0
        var terminals = 0
        var helperCalls = 0
        var helperFailed = 0
        var tokensIn = 0
        var tokensOut = 0
        var tokS: Double? = nil
        var runMinutes: Double? = nil
        var finished = 0
        var errored = 0
        var savedUsd: Double = 0
        /// The daemon's sentence for the block.
        var words = ""

        enum CodingKeys: String, CodingKey {
            case sessions, finished, errored, words
            case cardRuns = "card_runs"
            case terminals
            case helperCalls = "helper_calls"
            case helperFailed = "helper_failed"
            case tokensIn = "tokens_in"
            case tokensOut = "tokens_out"
            case tokS = "tok_s"
            case runMinutes = "run_minutes"
            case savedUsd = "saved_usd"
        }

        init() {}

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            sessions = c.value(.sessions, 0)
            cardRuns = c.value(.cardRuns, 0)
            terminals = c.value(.terminals, 0)
            helperCalls = c.value(.helperCalls, 0)
            helperFailed = c.value(.helperFailed, 0)
            tokensIn = c.value(.tokensIn, 0)
            tokensOut = c.value(.tokensOut, 0)
            tokS = c.maybe(.tokS)
            runMinutes = c.maybe(.runMinutes)
            finished = c.value(.finished, 0)
            errored = c.value(.errored, 0)
            savedUsd = c.value(.savedUsd, 0)
            words = c.value(.words, "")
        }
    }

    /// The last Test speed result, or the words for none.
    struct SpeedTest: Decodable, Equatable {
        var ran = false
        var running = false
        var ok = false
        var tokS: Double = 0
        var ttftMs = 0
        var model = ""
        var words = ""

        enum CodingKeys: String, CodingKey {
            case ran, running, ok, model, words
            case tokS = "tok_s"
            case ttftMs = "ttft_ms"
        }

        init() {}

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            ran = c.value(.ran, false)
            running = c.value(.running, false)
            ok = c.value(.ok, false)
            tokS = c.value(.tokS, 0)
            ttftMs = c.value(.ttftMs, 0)
            model = c.value(.model, "")
            words = c.value(.words, "")
        }
    }

    /// `up`, `down`, `no_model`, or `""` for an older daemon.
    var state = ""
    var headline = ""
    var version = ""
    var models: [String] = []
    var memoryWords = ""
    /// Non-empty when Ollama gives the model a window too short for Claude
    /// Code; drawn amber, never red.
    var contextWarning = ""
    var caveat = ""
    var savingsNote = ""
    var today = Figures()
    var month = Figures()
    var speedTest = SpeedTest()
    /// Whether this daemon takes `model` on `spawn_terminal`.
    var terminalSupported = false

    enum CodingKeys: String, CodingKey {
        case state, headline, version, models, caveat, today, month
        case memoryWords = "memory_words"
        case contextWarning = "context_warning"
        case savingsNote = "savings_note"
        case speedTest = "speed_test"
        case terminalSupported = "terminal_supported"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        state = c.value(.state, "")
        headline = c.value(.headline, "")
        version = c.value(.version, "")
        models = c.value(.models, [])
        memoryWords = c.value(.memoryWords, "")
        contextWarning = c.value(.contextWarning, "")
        caveat = c.value(.caveat, "")
        savingsNote = c.value(.savingsNote, "")
        today = c.value(.today, Figures())
        month = c.value(.month, Figures())
        speedTest = c.value(.speedTest, SpeedTest())
        terminalSupported = c.value(.terminalSupported, false)
    }
}

/// The LOCAL / ROUTER mark's one rule: a fleet row wears it when the daemon
/// says the session runs on the local model (`LOCAL`) or through the model
/// router (`ROUTER`). The panel never infers it from a model name
/// (`LocalMark` is byte-equal with the phone's).
enum LocalMark {
    /// The word on a row the daemon records as running on the local model
    /// (a Lead Agents tab included).
    static let local = "LOCAL"

    static func word(_ agent: Agent) -> String {
        agent.routerModel.isEmpty ? local : "ROUTER"
    }

    static func shown(_ agent: Agent) -> Bool {
        !agent.localModel.isEmpty || !agent.routerModel.isEmpty
    }

    /// What a screen reader says for the mark.
    static func spoken(_ agent: Agent) -> String {
        if !agent.routerModel.isEmpty {
            return "running through the model router, \(agent.routerModel)"
        }
        return "running on the local model, \(agent.localModel)"
    }
}

/// The `local_split` section of `/api/state` (Mac Settings only; loopback
/// door): split traffic's mode, the model it runs on, the proxy's state and
/// the daemon's own headline (`docs/local-model.md`, *Split traffic*). Every
/// key tolerant, none required; an absent section reads as off.
struct LocalSplitSection: Decodable, Equatable {
    /// `off`, `background` or `helpers`; `""` for an older daemon.
    var mode = ""
    var model = ""
    /// `off`, `up` or `down`.
    var proxy = ""
    var headline = ""

    enum CodingKeys: String, CodingKey {
        case mode, model, proxy, headline
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        mode = c.value(.mode, "")
        model = c.value(.model, "")
        proxy = c.value(.proxy, "")
        headline = c.value(.headline, "")
    }
}

/// The `model_router` section of `/api/state` (Mac Settings only; loopback
/// door): the daemon's own words for the model router (`docs/local-model.md`,
/// *The model router*). Every key tolerant, none required; an absent section
/// reads as off with no words.
struct ModelRouterSection: Decodable, Equatable {
    var enabled = false
    /// `off`, `down`, `needs_key`, `no_model`, `up`, or `""` for an older daemon.
    var state = ""
    var headline = ""
    var howTo = ""
    var models: [String] = []
    var caveat = ""
    var keySet = false

    enum CodingKeys: String, CodingKey {
        case enabled, state, headline, models, caveat
        case howTo = "how_to"
        case keySet = "key_set"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        enabled = c.value(.enabled, false)
        state = c.value(.state, "")
        headline = c.value(.headline, "")
        howTo = c.value(.howTo, "")
        models = c.value(.models, [])
        caveat = c.value(.caveat, "")
        keySet = c.value(.keySet, false)
    }
}

/// The `factory` section of `/api/state` (`factory_flow.section`): how work
/// flows and the Delivery Agent's fixes, every line made by the daemon and
/// drawn as it is. Every key tolerant; an absent section reads as unavailable.
struct FactorySection: Decodable, Equatable {
    struct Station: Decodable, Equatable, Identifiable {
        var id = ""
        var label = ""
        var line = ""
        var worst = false

        enum CodingKeys: String, CodingKey { case id, label, line, worst }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = c.value(.id, "")
            label = c.value(.label, "")
            line = c.value(.line, "")
            worst = c.value(.worst, false)
        }
    }

    struct Fix: Decodable, Equatable, Identifiable {
        var id = ""
        var title = ""
        var line = ""

        enum CodingKeys: String, CodingKey { case id, title, line }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = c.value(.id, "")
            title = c.value(.title, "")
            line = c.value(.line, "")
        }
    }

    var available = false
    /// Its conversation is open.
    var open = false
    /// The person's switch for its own fixes on main.
    var landing = false
    var stations: [Station] = []
    var fixes: [Fix] = []

    enum CodingKeys: String, CodingKey { case available, open, landing, stations, fixes }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        open = c.value(.open, false)
        landing = c.value(.landing, false)
        stations = c.value(.stations, [])
        fixes = c.value(.fixes, [])
    }
}
