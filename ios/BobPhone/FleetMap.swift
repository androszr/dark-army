import Foundation

/// The fleet activity map's rules, Foundation-only and table-tested
/// (`FleetMapRulesTests`). The daemon decides every fact on the map (the
/// bucket, the station of a call, how a call ended); these functions only
/// fold what it sent for drawing. Nothing here reads a clock: flight timing
/// is a pure function of the pane's own arrival stamp.
/// Contract: `docs/fleet-map-contract.md`.

/// One line of the feed under the map.
struct FleetFeedRow: Equatable {
    var sessionId: String
    var name: String
    var station: String
    var tool: String
    var end: FleetCallEnd
    /// Further finished calls folded into this row ("+2").
    var extra: Int
    var seq: Int

    var symbol: String { FleetMap.symbol(for: end) }
}

enum FleetMap {
    /// Hues an agent can wear. Amber and red are never members: they mean
    /// "waiting" and "failed" on this map.
    static let paletteSize = 8

    /// How long one pulse takes to fly from a portrait to its station.
    static let flight: Double = 0.6

    /// An agent's colour slot: its index in the tab's `byStart` order.
    static func colorIndex(sessionId: String, in ordered: [String]) -> Int {
        guard let at = ordered.firstIndex(of: sessionId) else { return 0 }
        return at % paletteSize
    }

    /// Running calls per station across the tab's sessions: two agents in
    /// Files at once read 2. Sessions outside `sessionIds` count for nothing.
    static func stationCounts(calls: [String: [FleetCall]],
                              in sessionIds: [String]) -> [String: Int] {
        var out: [String: Int] = [:]
        for sid in sessionIds {
            for call in calls[sid] ?? [] where call.end == .running {
                out[call.station, default: 0] += 1
            }
        }
        return out
    }

    /// Failed calls per station for sessions whose error count is still
    /// standing (it clears on that agent's next prompt).
    static func failedCounts(sessions: [String: FleetSessionActivity],
                             in sessionIds: [String]) -> [String: Int] {
        var out: [String: Int] = [:]
        for sid in sessionIds {
            guard let activity = sessions[sid], activity.errors > 0 else { continue }
            for (station, n) in activity.errorsByStation where n > 0 {
                out[station, default: 0] += n
            }
        }
        return out
    }

    static func symbol(for end: FleetCallEnd) -> String {
        switch end {
        case .running: return "●"
        case .done: return "·"
        case .failed: return "✕"
        }
    }

    /// The feed: every running call (the current actions) then the newest
    /// finished rows, at most `limit` of those, newest first. A run of
    /// consecutive finished calls by one agent at one station folds into one
    /// row carrying `extra`. Folding is per agent, so another agent's call in
    /// between never breaks a run.
    static func feedRows(sessions: [String: [FleetCall]],
                         names: [String: String],
                         in sessionIds: [String],
                         limit: Int = 16) -> [FleetFeedRow] {
        var rows: [FleetFeedRow] = []
        // Only the tab's own sessions: another project's calls, or a ring
        // whose session is no longer a live row, never reach this tab's feed.
        for sid in sessionIds {
            let calls = sessions[sid] ?? []
            var folded: [FleetFeedRow] = []
            // Newest first within the agent.
            for call in calls.sorted(by: { $0.seq > $1.seq }) {
                if call.end == .done, var last = folded.last,
                   last.end == .done, last.station == call.station {
                    last.extra += 1
                    folded[folded.count - 1] = last
                    continue
                }
                folded.append(FleetFeedRow(
                    sessionId: sid, name: names[sid] ?? String(sid.prefix(6)),
                    station: call.station, tool: call.tool, end: call.end,
                    extra: 0, seq: call.seq))
            }
            rows.append(contentsOf: folded)
        }
        rows.sort { $0.seq > $1.seq }
        let running = rows.filter { $0.end == .running }
        let finished = rows.filter { $0.end != .running }.prefix(max(0, limit))
        return Array(running) + Array(finished)
    }

    /// 0 at arrival, 1 once landed; a stamp of 0 (seen before the pane was
    /// watching) is always landed.
    static func pulseProgress(seenAt: Double, now: Double,
                              flight: Double = FleetMap.flight) -> Double {
        guard seenAt > 0, flight > 0 else { return 1 }
        return min(1, max(0, (now - seenAt) / flight))
    }

    /// Path width for an agent's use of one station: log-scaled, 1...4pt.
    static func thickness(count: Int) -> Double {
        guard count > 0 else { return 1 }
        return min(4, max(1, 1 + log2(Double(count) + 1) * 0.45))
    }

    /// A waiting agent parks a steady line on You and draws no motion.
    static func waitingLine(category: Category) -> Bool {
        category == .waiting
    }

    /// The calls that may fly: none for a waiting agent.
    static func pulsingCalls(category: Category, calls: [FleetCall]) -> [FleetCall] {
        waitingLine(category: category) ? [] : calls
    }

    /// One expanding ring when a turn ends (running to anything else).
    static func turnEndedRing(previous: Category?, current: Category) -> Bool {
        previous == .running && current != .running
    }

    // MARK: - Tiers and groups

    /// The chart's one-word role for a live row, in `ProjectRailRules.split`'s
    /// order: chief, support, lead (Lead Agents' own sessions), then a card or
    /// project agent.
    static func role(sessionId: String, originBy: String,
                     mission: MissionSection) -> FleetRole {
        if !sessionId.isEmpty {
            if mission.tabs.contains(where: { $0.chief && $0.sessionId == sessionId }) {
                return .chief
            }
            if mission.tabs.contains(where: { $0.support && $0.sessionId == sessionId }) {
                return .support
            }
            // Scout: an agent of his own, never one of Lead Agents.
            if mission.tabs.contains(where: { $0.scout && $0.sessionId == sessionId }) {
                return .agent
            }
            if mission.tabs.contains(where: { $0.delivery && $0.sessionId == sessionId }) {
                return .delivery
            }
        }
        if CommRules.isMissionRow(sessionId: sessionId, originBy: originBy,
                                  missionSessionId: mission.sessionId,
                                  tabSessionIds: mission.tabs.map(\.sessionId)) {
            return .lead
        }
        return .agent
    }

    /// The name drawn under a portrait: the row's nickname, and for a Lead
    /// Agents row `LA ` before it (`LA Alpha`, the daemon's own name for the
    /// tab, `mission.row_name`); six characters of the id while it has no
    /// nickname yet. Byte-equal on the phone (`test_phone_fleet_map.py`).
    static func nodeName(nickname: String, sessionId: String,
                         role: FleetRole) -> String {
        if nickname.isEmpty { return String(sessionId.prefix(6)) }
        return role == .lead ? "LA " + nickname : nickname
    }

    /// Whether a live row gets a portrait. A row Lead Agents' terminal
    /// opened (`originBy == "mission"`) does only while it is the main tab's
    /// or a tab's current session: after a `/clear`, a hand-off clearing the
    /// tab or a restart, the predecessor's row lingers in the roster under
    /// the same stamp, and drawing it would show two Lead Agents for one
    /// tab. With no mission section (an older Mac) every row is drawn.
    static func drawsOnMap(sessionId: String, originBy: String,
                           mission: MissionSection) -> Bool {
        guard originBy == "mission" else { return true }
        let current = ([mission.sessionId] + mission.tabs.map(\.sessionId))
            .filter { !$0.isEmpty }
        guard !current.isEmpty else { return true }
        return current.contains(sessionId)
    }

    /// The rows the map draws: `drawsOnMap`, then the first row per session
    /// id, order kept, so a session listed twice (a Lead Agents tab with
    /// live helpers is both a Fleet row and a Lead Agents row) is one
    /// portrait. One portrait per session, one Lead per tab.
    static func mapRows<Row>(_ rows: [Row], sessionId: (Row) -> String,
                             originBy: (Row) -> String,
                             mission: MissionSection) -> [Row] {
        var seen = Set<String>()
        return rows.filter { row in
            let sid = sessionId(row)
            guard drawsOnMap(sessionId: sid, originBy: originBy(row),
                             mission: mission) else { return false }
            return sid.isEmpty || seen.insert(sid).inserted
        }
    }

    // MARK: - Who is open

    /// The session ids of a tier's open tabs, `""` for one that has not named
    /// its session yet. "Open" is the tab's `alive`, as everywhere else; an
    /// exited main tab keeps its session id, so it is judged by the section's
    /// `alive` and `exited`, never by the id. The Scout Agent is an `.agent` (`role`),
    /// so his tab is no tier's.
    static func openTabs(_ role: FleetRole, mission: MissionSection) -> [String] {
        switch role {
        case .chief:
            return mission.tabs.filter { $0.chief && $0.alive }.map(\.sessionId)
        case .support:
            return mission.tabs.filter { $0.support && $0.alive }.map(\.sessionId)
        case .delivery:
            return mission.tabs.filter { $0.delivery && $0.alive }.map(\.sessionId)
        case .lead:
            let main = mission.alive && !mission.exited ? [mission.sessionId] : []
            return main + mission.tabs
                .filter { !$0.chief && !$0.support && !$0.delivery && !$0.scout && $0.alive }
                .map(\.sessionId)
        case .agent:
            return []
        }
    }

    /// The rows a Map draws. **A Map calls this one, with every live bucket
    /// and `finished`**: a finished Chief, Lead, Support Agent or
    /// Delivery Agent stays while its tab is open (and has no live row under
    /// the same id), a finished card agent and an abandoned row never do, and
    /// the rest goes through the four-argument `mapRows`, order kept.
    static func mapRows<Row>(_ rows: [Row], sessionId: (Row) -> String,
                             originBy: (Row) -> String,
                             category: (Row) -> Category,
                             mission: MissionSection) -> [Row] {
        let open = Set([FleetRole.chief, .lead, .support, .delivery]
            .flatMap { openTabs($0, mission: mission) }
            .filter { !$0.isEmpty })
        let live = Set(rows.filter { category($0) != .finished && category($0) != .abandoned }
            .map { sessionId($0) })
        let kept = rows.filter { row in
            switch category(row) {
            case .abandoned: return false
            case .finished:
                let sid = sessionId(row)
                return open.contains(sid) && !live.contains(sid)
            case .waiting, .running, .sleeping: return true
            }
        }
        return mapRows(kept, sessionId: sessionId, originBy: originBy, mission: mission)
    }

    /// The words under an empty tier. "Not open" and "none open" only when no
    /// tab of the tier is open; the Lead row of the chart holds Support and the
    /// Delivery Agent too.
    static func emptyTierWords(_ role: FleetRole, mission: MissionSection) -> String {
        if role == .chief {
            return openTabs(.chief, mission: mission).isEmpty
                ? "chief agent · not open" : "chief agent · open"
        }
        let open = [FleetRole.lead, .support, .delivery]
            .reduce(0) { $0 + openTabs($1, mission: mission).count }
        return open == 0 ? "lead agents · none open" : "lead agents · \(open) open"
    }

    /// The word spoken for a face: its ring's, except that a calm ring says
    /// whether the agent finished or is asleep.
    static func stateWord(category: Category, errors: Int) -> String {
        let ring = ringState(category: category, errors: errors)
        guard ring == .asleep else { return ringWord(ring) }
        return category == .finished ? "finished" : "asleep"
    }

    /// The line under a Chief, Lead, Support or Delivery face: the station of its
    /// running call, else "finished", else nothing.
    static func tierNote(category: Category, station: String) -> String {
        if !station.isEmpty { return station }
        return category == .finished ? "finished" : ""
    }

    /// Agents grouped under the card they work on: the board's binding
    /// (`card(forSession:)`), else the row's `originCard`. Singles are kept,
    /// groups stay in row order, and rows with no card form one last group.
    /// A card in Done whose session is still open says so before its title and
    /// stands after the cards under way: it is not one of them.
    static func groups(rows: [Agent], board: Board) -> [FleetGroup] {
        var order: [String] = []
        var members: [String: [String]] = [:]
        var noCard: [String] = []
        for agent in rows {
            let bound = board.card(forSession: agent.sessionId)?.id ?? ""
            let key = bound.isEmpty ? agent.originCard : bound
            if key.isEmpty {
                noCard.append(agent.sessionId)
                continue
            }
            if members[key] == nil { order.append(key) }
            members[key, default: []].append(agent.sessionId)
        }
        var out: [FleetGroup] = []
        var done: [FleetGroup] = []
        for key in order {
            let card = board.cards.first { $0.id == key }
            let title = card.map { $0.title.isEmpty ? "card \(key.prefix(6))" : $0.title }
                ?? "card \(key.prefix(6))"
            let finished = card?.column == "done"
            let group = FleetGroup(key: key, title: finished ? "Done · \(title)" : title,
                                   column: card?.column ?? "", sessionIds: members[key] ?? [])
            if finished { done.append(group) } else { out.append(group) }
        }
        out += done
        if !noCard.isEmpty {
            out.append(FleetGroup(key: "", title: "no card", column: "", sessionIds: noCard))
        }
        return out
    }

    // MARK: - Stations row

    /// The daemon's stations without `you`, which is the chart's top node.
    static func rowStations(_ all: [FleetStation]) -> [FleetStation] {
        all.filter { $0.id != "you" }
    }

    /// Where a call flies: asks go up to You, anything the row does not hold
    /// goes to `tools` by id.
    static func anchor(forStation id: String, in row: [FleetStation] = []) -> FleetAnchor {
        if id == "you" { return .you }
        if row.isEmpty || row.contains(where: { $0.id == id }) { return .station(id) }
        return .station("tools")
    }

    // MARK: - The board strip

    static let lanes = ["prep", "backlog", "in_progress", "done"]
    static let laneWords = ["prep": "Prep", "backlog": "Backlog",
                            "in_progress": "In progress", "done": "Done"]

    /// One card glides for this long.
    static let cardGlide: Double = 1.0

    /// Card id to column for the scope: every card, or one project's.
    static func columns(cards: [BoardCard], project: String?) -> [String: String] {
        var out: [String: String] = [:]
        for card in cards where project == nil || card.project == project {
            out[card.id] = card.column
        }
        return out
    }

    static func laneCounts(_ columns: [String: String]) -> [String: Int] {
        var out = Dictionary(uniqueKeysWithValues: lanes.map { ($0, 0) })
        for column in columns.values where out[column] != nil { out[column, default: 0] += 1 }
        return out
    }

    /// Cards present in both snapshots whose column changed, by id. An empty
    /// `previous` is a baseline, not a burst of moves.
    static func cardMoves(previous: [String: String],
                          current: [String: String]) -> [FleetCardMove] {
        guard !previous.isEmpty else { return [] }
        return current.keys.sorted().compactMap { id in
            guard let was = previous[id], let now = current[id], was != now else { return nil }
            return FleetCardMove(cardId: id, from: was, to: now)
        }
    }

    /// Feed lines for moves given oldest first: newest first, at most `limit`.
    static func moveLines(_ moves: [(FleetCardMove, title: String)], limit: Int = 4) -> [String] {
        moves.reversed().prefix(max(0, limit)).map { move, title in
            let from = laneWords[move.from] ?? move.from
            let to = laneWords[move.to] ?? move.to
            return "⇄ \(title.prefix(28))  \(from) → \(to)"
        }
    }

    // MARK: - Hand-offs

    /// A hand-off line is lit while the delegate is live; a sleeping one is
    /// dark at once, whatever the wire still says.
    static func handoffLit(target: String?, category: Category) -> Bool {
        target != nil && (category == .running || category == .waiting)
    }

    // MARK: - Rings, tiles, flow and helpers

    /// The one ring every face wears: waiting wins (it is the person's turn),
    /// then a standing error count (the daemon's `fleet_activity`, cleared on
    /// the agent's next prompt), then running; everything else is asleep.
    static func ringState(category: Category, errors: Int) -> FleetRingState {
        if category == .waiting { return .waiting }
        if errors > 0 { return .failing }
        if category == .running { return .working }
        return .asleep
    }

    /// How much of the ring is drawn: context used, a full ring where none
    /// is reported, and always full while asleep.
    static func ringFill(state: FleetRingState, ctxPercent: Double?) -> Double {
        if state == .asleep { return 1 }
        guard let pct = ctxPercent else { return 1 }
        return min(1, max(0, pct / 100))
    }

    static func ringWord(_ s: FleetRingState) -> String {
        switch s {
        case .working: return "working"
        case .waiting: return "waiting on you"
        case .failing: return "failing"
        case .asleep: return "resting"
        }
    }

    static let legendStates: [FleetRingState] = [.working, .waiting, .failing, .asleep]
    static let legendFill = "ring fill = context used"

    /// A tile's border tint: waiting if any member waits, else failing.
    static func tileTint(_ states: [FleetRingState]) -> FleetRingState? {
        if states.contains(.waiting) { return .waiting }
        if states.contains(.failing) { return .failing }
        return nil
    }

    /// A card's short id as the board writes it: eight characters.
    static func cardTag(_ id: String) -> String {
        id.isEmpty ? "" : "⌗" + String(id.prefix(8))
    }

    /// The line under a card agent's face: its station, then the tool it is
    /// running; nothing while no call runs.
    static func agentNote(stationLabel: String, tool: String) -> String {
        guard !stationLabel.isEmpty else { return "" }
        return tool.isEmpty ? stationLabel : stationLabel + " · " + shortTool(tool)
    }

    /// The In progress lane's second line. With no single limit (several
    /// projects) only the running count; otherwise `n/limit`, and a full
    /// limit says so.
    static func inProgressNote(running: Int, limit: Int?, wide: Bool) -> String {
        guard let limit else { return running > 0 ? "\(running) running" : "" }
        let cap = max(1, limit)
        let base = "\(running)/\(cap)"
        guard running >= cap else { return base }
        return base + (wide ? " · parallel limit full" : " · full")
    }

    /// The Backlog lane's second line.
    static func backlogNote(queued: Int) -> String {
        queued > 0 ? "\(queued) queued" : ""
    }

    /// The label under a name for an agent with helpers.
    static func helperLabel(count: Int, portrait: Double) -> String {
        guard count > 0 else { return "" }
        return portrait >= 32 ? "+\(count) helpers" : "+\(count)"
    }

    /// Where helper dots sit round a face: at most eight, spread over the
    /// upper arc from 200 to 340 degrees (radians, clockwise on screen with y
    /// down), so no dot lands on the name below.
    static func satelliteAngles(count: Int) -> [Double] {
        let n = min(max(0, count), 8)
        guard n > 0 else { return [] }
        let from = 200.0 * Double.pi / 180
        let to = 340.0 * Double.pi / 180
        guard n > 1 else { return [(from + to) / 2] }
        return (0..<n).map { from + (to - from) * Double($0) / Double(n - 1) }
    }

    // MARK: - Layout (computed, never measured)

    /// Portrait edge: shrinks as the chart fills, so twenty still fit.
    static func portraitSize(count: Int) -> Double {
        switch count {
        case ...3: return 48
        case 4...6: return 40
        case 7...12: return 32
        default: return 26
        }
    }

    static func layout(width: Double, leads: Int, groupSizes: [Int],
                       stations: Int, compact: Bool = false) -> FleetMapLayout {
        let total = groupSizes.reduce(0, +)
        // Compact is the dashboard's: small card tiles, and no "+n helpers"
        // line under any face (the helper dots say it).
        let portrait = compact ? compactFace : portraitSize(count: total)
        let helpers = compact ? 0 : helperBlock
        let leadPortrait = 36.0
        let youY = youFace / 2 + 8
        let chiefY = youY + youFace / 2 + (compact ? 16 : 22) + chiefFace / 2
        // The Chief's face, name, note and helper line end here; the bus to
        // the Lead and Support Agents runs below it, never through the name.
        let chiefLabelBottom = chiefY + chiefFace / 2 + 2 + labelBlock
            + noteBlock + helpers
        let leadBus = chiefLabelBottom + 10
        // Leads row: wraps past what the width holds.
        let leadPitch = 72.0
        let perRow = max(1, Int(width / leadPitch))
        let leadRows = max(1, Int((Double(max(leads, 1)) / Double(perRow)).rounded(.up)))
        let leadRowH = leadPortrait + 4 + labelBlock + noteBlock + helpers + 14
        let leadsTop = leadBus + (compact ? 12 : 16) + leadPortrait / 2
        var leadPoints: [CGPoint] = []
        for i in 0..<leads {
            let row = i / perRow
            let inRow = min(perRow, leads - row * perRow)
            let col = i % perRow
            let x = width / 2 + (Double(col) - Double(inRow - 1) / 2) * leadPitch
            leadPoints.append(CGPoint(x: x, y: leadsTop + Double(row) * leadRowH))
        }
        let leadsBottom = leadsTop + Double(leadRows - 1) * leadRowH + leadPortrait / 2 + 2
            + labelBlock + noteBlock + helpers
        // Board strip: four lanes joined by three arrow gaps.
        let laneTop = leadsBottom + (compact ? 12 : 18)
        let laneH = laneHeight
        let laneW = (width - 8 - 3 * laneGap) / 4
        let laneRects = (0..<4).map {
            CGRect(x: 4 + Double($0) * (laneW + laneGap), y: laneTop,
                   width: laneW, height: laneH)
        }
        // Groups (card tiles) flow left to right and wrap.
        let pitch = portrait + 16
        let header = compact ? compactTitle : tileHeader
        let headerGap = compact ? 0.0 : 6.0
        let rowH = compact ? compactTile - compactTitle
            : portrait + 4 + labelBlock + noteBlock + helperBlock + 14
        let narrowest = compact ? compactTile : tileMinWidth
        let maxCols = max(1, Int((width - 16) / pitch))
        var frames: [FleetGroupFrame] = []
        var cursorX = 4.0
        var cursorY = laneTop + laneH + (compact ? 12 : 20)
        var lineH = 0.0
        for size in groupSizes {
            let cols = max(1, min(size, maxCols))
            let rows = max(1, Int((Double(size) / Double(cols)).rounded(.up)))
            let w = min(max(narrowest, Double(cols) * pitch + 8), width - 8)
            let h = header + headerGap + Double(rows) * rowH
            if cursorX + w > width - 4 && cursorX > 4 {
                cursorX = 4
                cursorY += lineH + 6
                lineH = 0
            }
            let rect = CGRect(x: cursorX, y: cursorY, width: w, height: h)
            let inset = max(0, (w - Double(cols) * pitch) / 2)
            let centers = (0..<size).map { i in
                CGPoint(x: rect.minX + inset + pitch * (Double(i % cols) + 0.5),
                        y: rect.minY + header + headerGap + Double(i / cols) * rowH
                            + portrait / 2 + (compact ? 5 : 2))
            }
            frames.append(FleetGroupFrame(rect: rect, centers: centers))
            cursorX += w + 6
            lineH = max(lineH, h)
        }
        // No card agent running: one short line of words in place of the
        // group boxes, not an empty field.
        let groupsBottom = frames.isEmpty ? laneTop + laneH + 30 : cursorY + lineH
        let stationsY = groupsBottom + (frames.isEmpty ? 30 : compact ? 26 : 48)
        let n = max(1, stations)
        let points = (0..<stations).map {
            CGPoint(x: width * (Double($0) + 0.5) / Double(n), y: stationsY)
        }
        return FleetMapLayout(width: width, height: stationsY + 40,
                              portrait: portrait, leadPortrait: leadPortrait,
                              you: CGPoint(x: width / 2, y: youY),
                              chief: CGPoint(x: width / 2, y: chiefY),
                              leadBus: leadBus,
                              leads: leadPoints, lanes: laneRects,
                              groups: frames, stations: points)
    }

    /// The Chief Agent's face edge.
    static let chiefFace = 44.0
    /// The person's own face on the You node: Androll's portrait.
    static let youFace = 32.0
    static let youSlug = "androll"
    /// Under a face: gap, state rule, gap, the name line.
    static let labelBlock = 2.0 + 2 + 2 + 12
    /// The current-station note under every face.
    static let noteBlock = 2.0 + 10
    /// The "+n helpers" line under the note.
    static let helperBlock = 2.0 + 10
    /// A card tile's header: the title (two lines), the short id, the
    /// figures line and the run-health chip.
    static let tileHeader = 76.0
    /// The narrowest a card tile is drawn, so its title and figures read.
    static let tileMinWidth = 160.0
    /// The dashboard's compact tile: its height, its width for one agent,
    /// its portrait and its one-line title.
    static let compactTile = 70.0
    static let compactFace = 32.0
    static let compactTitle = 12.0
    /// The gap between two lanes, where the flow arrow sits.
    static let laneGap = 12.0
    /// A lane's height: the word and count, then its note.
    static let laneHeight = 38.0

    /// How far below its face centre a portrait's whole block (face, rule,
    /// name, note) is centred, so the face itself sits on the layout point.
    static func portraitDrop(face: Double, note: Bool, helpers: Bool = true) -> Double {
        (labelBlock + (note ? noteBlock + (helpers ? helperBlock : 0) : 0)) / 2
    }

    /// A tool name as a person reads it: an MCP tool loses its
    /// `mcp__<server>__` prefix (`mcp__dark-army__dark_army_delegate` reads
    /// `dark_army_delegate`); anything else is kept as it is.
    static func shortTool(_ tool: String) -> String {
        guard tool.hasPrefix("mcp__") else { return tool }
        let rest = tool.dropFirst(5)
        guard let sep = rest.range(of: "__") else { return tool }
        let name = rest[sep.upperBound...]
        return name.isEmpty ? tool : String(name)
    }
}

enum FleetRole: String, Equatable { case chief, lead, support, delivery, agent }

/// What a face's ring says: the one reading of the agent's state.
enum FleetRingState: String, Equatable, CaseIterable { case working, waiting, failing, asleep }

enum FleetAnchor: Equatable {
    case you
    case station(String)
}

struct FleetGroup: Equatable {
    var key: String
    var title: String
    var column: String
    var sessionIds: [String]
}

struct FleetGroupFrame: Equatable {
    var rect: CGRect
    var centers: [CGPoint]
}

struct FleetCardMove: Equatable {
    var cardId: String
    var from: String
    var to: String
}

struct FleetMapLayout: Equatable {
    var width: Double
    var height: Double
    var portrait: Double
    var leadPortrait: Double
    var you: CGPoint
    var chief: CGPoint
    /// The horizontal bus the Chief's hand-off lines branch from.
    var leadBus: Double
    var leads: [CGPoint]
    var lanes: [CGRect]
    var groups: [FleetGroupFrame]
    var stations: [CGPoint]
}
