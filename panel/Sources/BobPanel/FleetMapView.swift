import SwiftUI

// The dashboard's Map, with no scroll of its own (it draws at its natural
// height inside the page's one scroll): the software factory as an org chart read top to bottom
// (you, the Chief Agent, Lead and Support Agents, the board's four columns,
// the card agents grouped under their cards, and the six stations along the
// bottom), every tool call flying down to its station in that agent's colour
// and every card move gliding across the board strip. Everything on it is a
// fact the daemon already stated (bucket, context figure, stations, calls,
// hand-offs); the pane only draws. Read-only apart from opening an agent.
// `docs/fleet-map-contract.md`.

/// A card's column change the pane saw while watching.
struct FleetMoveStamp: Equatable {
    var move: FleetCardMove
    var title: String
    /// 0 when seen while settling or hidden (reads as landed).
    var seenAt: Double
}

/// Everything the canvas needs, folded once per body, never per frame.
private struct FleetChartPlan {
    var layout: FleetMapLayout
    var rowStations: [FleetStation]
    var positions: [String: CGPoint]
    var roles: [String: FleetRole]
    var groups: [FleetGroup]
    var counts: [String: Int]
    var failed: [String: Int]
    var laneCounts: [String: Int]
    var hasChief: Bool
    var leadIds: [String]
    /// Each lane's second line (`FleetMap.inProgressNote` / `backlogNote`).
    var laneNotes: [String]
    var laneNoteFull: Bool
}

/// The map and the feed beneath it. `agents` are the rows of the projects in
/// view (`DashboardRules.mapRows`), in `byStart` order; the colour slot is the index in that order.
struct FleetMapPane: View {
    let agents: [SectionRow]
    let activity: FleetActivitySection
    let board: Board
    let mission: MissionSection
    /// The projects chosen on the rail; none is every project.
    let scope: Set<String>
    let visible: Bool
    let reduceMotion: Bool
    let selected: String?
    let onSelect: (SectionRow) -> Void
    /// The dashboard's smaller drawing of the same map: compact card tiles,
    /// one feed line. The expanded Map is the full drawing.
    var compact = false

    /// `seq` -> the wall-clock second this pane first saw it. A call seen
    /// while the pane was not watching is stamped 0, which reads as landed.
    @State private var arrivals: [Int: Double] = [:]
    @State private var watchingSince: Double = 0
    @State private var settle = 0
    @State private var previousCategory: [String: Category] = [:]
    @State private var endedAt: [String: Double] = [:]
    @State private var previousColumns: [String: String] = [:]
    @State private var moves: [FleetMoveStamp] = []
    @State private var handoffSeen: [String: Double] = [:]

    private static let palette: [Color] = [
        Color(red: 0.30, green: 0.80, blue: 0.95),
        Color(red: 0.62, green: 0.50, blue: 0.95),
        Color(red: 0.90, green: 0.40, blue: 0.80),
        Color(red: 0.60, green: 0.90, blue: 0.35),
        Color(red: 0.25, green: 0.85, blue: 0.65),
        Color(red: 0.35, green: 0.55, blue: 1.00),
        Color(red: 1.00, green: 0.60, blue: 0.75),
        Color(red: 0.85, green: 0.88, blue: 0.90),
    ]

    /// The rail's drawn width, dragged between 360 and 640 (`FleetRailLayout`).
    @Environment(\.fleetRailWidth) private var railWidth
    private var side: Double { Double(railWidth - 24) }
    private var ids: [String] { agents.map(\.agent.sessionId) }
    private var stations: [FleetStation] { activity.stations }

    private func colour(_ sid: String) -> Color {
        Self.palette[FleetMap.colorIndex(sessionId: sid, in: ids)]
    }

    private var callsBySession: [String: [FleetCall]] {
        activity.sessions.mapValues(\.calls)
    }

    private func now() -> Double { Date().timeIntervalSince1970 }

    private var columnsNow: [String: String] {
        FleetMap.columns(cards: DashboardRules.scoped(board.cards, selected: scope), project: nil)
    }

    private var anyInFlight: Bool {
        let t = now()
        return arrivals.contains { _, seen in
            seen > 0 && FleetMap.pulseProgress(seenAt: seen, now: t) < 1
        } || endedAt.values.contains { t - $0 < 0.8 }
            || moves.contains {
                $0.seenAt > 0 && FleetMap.pulseProgress(seenAt: $0.seenAt, now: t,
                                                       flight: FleetMap.cardGlide) < 1
            }
            || handoffSeen.values.contains {
                $0 > 0 && FleetMap.pulseProgress(seenAt: $0, now: t) < 1
            }
    }

    var body: some View {
        VStack(spacing: compact ? 8 : 12) {
            if !activity.available || stations.isEmpty {
                Text("No activity yet")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .frame(maxWidth: .infinity, minHeight: 80)
            } else {
                FleetRingLegend(font: 9)
                    .padding(.horizontal, 4)
                mapBody
            }
            if compact {
                // One line of recent activity along the bottom edge.
                feed(maxRows: 1)
            } else {
                feed()
            }
        }
        .padding(.vertical, 6)
        .onAppear {
            watchingSince = now()
            previousColumns = columnsNow
            mint()
            noteCategories()
            noteHandoffs()
        }
        .onChange(of: activity) { _, _ in mint(); noteCategories(); noteHandoffs() }
        .onChange(of: agents.map(\.category)) { _, _ in noteCategories() }
        .onChange(of: columnsNow) { _, current in noteMoves(current) }
        .onChange(of: visible) { _, nowVisible in
            if nowVisible { watchingSince = now() }
        }
    }

    private func feed(maxRows: Int? = nil) -> FleetFeed {
        let fresh = moves.last.map { FleetFeed.moveIsFresh(seenAt: $0.seenAt, now: now()) }
        return FleetFeed(rows: FleetMap.feedRows(sessions: callsBySession, names: nameMap, in: ids),
                         labels: Dictionary(stations.map { ($0.id, $0.label) },
                                            uniquingKeysWith: { first, _ in first }),
                         moves: FleetMap.moveLines(moves.map { ($0.move, $0.title) }),
                         maxRows: maxRows,
                         freshMove: fresh ?? false)
    }

    private var nameMap: [String: String] {
        Dictionary(agents.map {
            ($0.agent.sessionId,
             $0.agent.nickname.isEmpty ? String($0.agent.sessionId.prefix(6))
                                       : $0.agent.nickname)
        }, uniquingKeysWith: { first, _ in first })
    }

    /// Stamp unseen calls. The first second after the pane starts watching
    /// stamps 0, so showing a hidden panel never plays catch-up motion.
    private func mint() {
        let t = now()
        let settling = t - watchingSince < 1.0
        var changed = false
        for session in activity.sessions.values {
            for call in session.calls where arrivals[call.seq] == nil {
                arrivals[call.seq] = (settling || !visible) ? 0 : t
                if !settling && visible { changed = true }
            }
        }
        // Every pass, not only past a size: the daemon's seq restarts at 1
        // with the daemon, and a stale stamp would swallow a new call's pulse.
        let live = Set(activity.sessions.values.flatMap { $0.calls.map(\.seq) })
        if arrivals.count != live.count {
            arrivals = arrivals.filter { live.contains($0.key) }
        }
        if changed { scheduleSettle() }
    }

    /// Stamp a hand-off the first time it is seen; forget the ones that ended.
    private func noteHandoffs() {
        let t = now()
        let settling = t - watchingSince < 1.0
        var changed = false
        for sid in activity.handoffs.keys where handoffSeen[sid] == nil {
            handoffSeen[sid] = (settling || !visible) ? 0 : t
            if !settling && visible { changed = true }
        }
        if handoffSeen.count != activity.handoffs.count {
            handoffSeen = handoffSeen.filter { activity.handoffs[$0.key] != nil }
        }
        if changed { scheduleSettle() }
    }

    /// A column change seen while watching: its feed line is always kept, its
    /// glide only when the pane was watching.
    private func noteMoves(_ current: [String: String]) {
        let found = FleetMap.cardMoves(previous: previousColumns, current: current)
        previousColumns = current
        guard !found.isEmpty else { return }
        let t = now()
        let settling = t - watchingSince < 1.0
        for move in found {
            let title = board.cards.first { $0.id == move.cardId }?.title ?? ""
            moves.append(FleetMoveStamp(
                move: move, title: title.isEmpty ? "card \(move.cardId.prefix(6))" : title,
                seenAt: (settling || !visible) ? 0 : t))
        }
        if moves.count > 4 { moves.removeFirst(moves.count - 4) }
        if !settling && visible {
            scheduleSettle()
            // The compact Map's line goes back to the calls once the move
            // is no longer news.
            DispatchQueue.main.asyncAfter(deadline: .now() + FleetFeed.moveFreshFor + 0.3) {
                settle += 1
            }
        }
    }

    private func noteCategories() {
        let t = now()
        for row in agents {
            let sid = row.agent.sessionId
            if FleetMap.turnEndedRing(previous: previousCategory[sid],
                                      current: row.category), visible {
                endedAt[sid] = t
                scheduleSettle()
            }
            previousCategory[sid] = row.category
        }
    }

    /// One state change after the flight, so `anyInFlight` is re-read and the
    /// clock pauses; the TimelineView would otherwise keep ticking.
    private func scheduleSettle() {
        DispatchQueue.main.asyncAfter(deadline: .now()
                                      + max(FleetMap.flight, FleetMap.cardGlide) + 0.3) {
            settle += 1
        }
    }

    // MARK: - The map

    private func role(_ row: SectionRow) -> FleetRole {
        FleetMap.role(sessionId: row.agent.sessionId, originBy: row.agent.originBy,
                      mission: mission)
    }

    private var plan: FleetChartPlan {
        let chief = agents.first { role($0) == .chief }
        let leads = agents.filter { [.lead, .support, .delivery].contains(role($0)) }
        let cardRows = agents.filter { role($0) == .agent }
        let groups = FleetMap.groups(rows: cardRows.map(\.agent), board: board)
        let row = FleetMap.rowStations(stations)
        let layout = FleetMap.layout(width: side, leads: leads.count,
                                     groupSizes: groups.map { $0.sessionIds.count },
                                     stations: row.count, compact: compact)
        var positions: [String: CGPoint] = [:]
        if let chief { positions[chief.agent.sessionId] = layout.chief }
        for (i, lead) in leads.enumerated() where i < layout.leads.count {
            positions[lead.agent.sessionId] = layout.leads[i]
        }
        for (group, frame) in zip(groups, layout.groups) {
            for (sid, centre) in zip(group.sessionIds, frame.centers) { positions[sid] = centre }
        }
        let roles = Dictionary(agents.map { ($0.agent.sessionId, role($0)) },
                               uniquingKeysWith: { first, _ in first })
        return FleetChartPlan(
            layout: layout, rowStations: row, positions: positions, roles: roles,
            groups: groups,
            counts: FleetMap.stationCounts(calls: callsBySession, in: ids),
            failed: FleetMap.failedCounts(sessions: activity.sessions, in: ids),
            laneCounts: FleetMap.laneCounts(columnsNow),
            hasChief: chief != nil,
            leadIds: leads.map(\.agent.sessionId),
            laneNotes: laneNotes(width: Double(layout.lanes.first?.width ?? 0)),
            laneNoteFull: laneNoteFull)
    }

    /// The parallel limit's reading for the scope: one project's own, or the
    /// sums with no single denominator when several are in view. Every figure
    /// is the board's own rule (`running(in:)`, `queued(in:)`,
    /// `BoardProjectControls.resolvedLimit`); nothing is counted here.
    private var flow: (running: Int, queued: Int, limit: Int?) {
        let projects = DashboardRules.mapProjects(board.cards, selected: scope)
        let running = projects.reduce(0) { $0 + board.running(in: $1).count }
        let queued = projects.reduce(0) { $0 + board.queued(in: $1).count }
        guard projects.count == 1, let only = projects.first else {
            return (running, queued, nil)
        }
        let limit = BoardProjectControls.resolvedLimit(
            cards: board.cards.filter { $0.project == only },
            fallback: board.parallelLimit)
        return (running, queued, limit)
    }

    private var laneNoteFull: Bool {
        let f = flow
        guard let limit = f.limit else { return false }
        return f.running >= max(1, limit)
    }

    private func laneNotes(width: Double) -> [String] {
        let f = flow
        return FleetMap.lanes.map { key in
            switch key {
            case "in_progress":
                return FleetMap.inProgressNote(running: f.running, limit: f.limit,
                                               wide: width >= 120)
            case "backlog": return FleetMap.backlogNote(queued: f.queued)
            default: return ""
            }
        }
    }

    private var mapBody: some View {
        let plan = plan
        let layout = plan.layout
        // Reading `settle` makes its bump re-run this body (so `anyInFlight` is
        // re-read and the clock pauses) without replacing a single view.
        _ = settle
        let paused = !visible || reduceMotion || !anyInFlight
        let rowsById = Dictionary(agents.map { ($0.agent.sessionId, $0) },
                                  uniquingKeysWith: { first, _ in first })
        let asks = ChiefAsks.count(mission.chiefAsks)
        return ZStack {
            // Three layers: everything still is drawn once per change, and only
            // what flies is drawn on the clock. In one Canvas the whole chart
            // was drawn again thirty times a second, for a dot.
            Canvas { gc, _ in drawStill(&gc, plan: plan) }
                .frame(width: side, height: layout.height)
                .accessibilityHidden(true)
            // `AnimationTimelineSchedule` is the type behind `.animation(...)`; spelled
            // out so the reduced-motion sweep sees no bare modifier.
            TimelineView(AnimationTimelineSchedule(minimumInterval: 1.0 / 30.0,
                                                   paused: paused)) { context in
                Canvas { gc, _ in
                    drawMoving(&gc, plan: plan, t: context.date.timeIntervalSince1970)
                }
            }
            .frame(width: side, height: layout.height)
            .accessibilityHidden(true)
            // Above the clock, so a pulse still arrives under its station.
            Canvas { gc, _ in drawStations(&gc, plan: plan) }
                .frame(width: side, height: layout.height)
                .accessibilityHidden(true)
            youNode
                .position(x: layout.you.x, y: layout.you.y)
            Text("You")
                .font(Theme.mono(10, weight: .medium))
                .foregroundStyle(Theme.phosphorBright)
                .fixedSize()
                .position(x: layout.you.x + FleetMap.youFace / 2 + 16, y: layout.you.y)
            if asks > 0 {
                Text("❓\(asks)")
                    .font(Theme.mono(10, weight: .medium))
                    .foregroundStyle(Theme.amber)
                    .position(x: layout.you.x + 20, y: (layout.you.y + layout.chief.y) / 2 - 8)
            }
            if !plan.hasChief {
                Text(FleetMap.emptyTierWords(.chief, mission: mission))
                    .font(Theme.mono(9))
                    .foregroundStyle(Theme.faint)
                    .position(x: layout.chief.x, y: layout.chief.y + 30)
            }
            if plan.leadIds.isEmpty {
                Text(FleetMap.emptyTierWords(.lead, mission: mission))
                    .font(Theme.mono(9))
                    .foregroundStyle(Theme.faint)
                    .position(x: layout.chief.x, y: layout.leadBus + 16)
            }
            if plan.groups.isEmpty, let lane = layout.lanes.last,
               let station = layout.stations.first {
                Text("no card agent running")
                    .font(Theme.mono(9))
                    .foregroundStyle(Theme.faint)
                    .position(x: layout.width / 2, y: (lane.maxY + station.y - 9) / 2)
            }
            ForEach(Array(layout.lanes.enumerated()), id: \.offset) { i, lane in
                let key = FleetMap.lanes[i]
                let note = i < plan.laneNotes.count ? plan.laneNotes[i] : ""
                VStack(spacing: 1) {
                    Text("\(FleetMap.laneWords[key] ?? key) \(plan.laneCounts[key] ?? 0)")
                        .font(Theme.mono(9))
                        .foregroundStyle(Theme.dim)
                        .lineLimit(1)
                    Text(note.isEmpty ? " " : note)
                        .font(Theme.mono(8))
                        .foregroundStyle(key == "in_progress" && plan.laneNoteFull
                                         ? Theme.attention : Theme.subtle)
                        .lineLimit(1)
                }
                .frame(width: lane.width - 4)
                .position(x: lane.midX, y: lane.midY)
            }
            ForEach(Array(zip(plan.groups, layout.groups).enumerated()), id: \.offset) { _, pair in
                tileHeader(pair.0, width: pair.1.rect.width - (compact ? 6 : 10))
                    .position(x: pair.1.rect.midX,
                              y: pair.1.rect.minY
                                  + (compact ? FleetMap.compactTitle : FleetMap.tileHeader) / 2 + 2)
            }
            ForEach(Array(plan.positions.keys.sorted()), id: \.self) { sid in
                if let row = rowsById[sid], let at = plan.positions[sid] {
                    let kind = plan.roles[sid] ?? .agent
                    let edge = kind == .chief ? FleetMap.chiefFace
                        : (kind == .agent ? layout.portrait : layout.leadPortrait)
                    portrait(row, size: edge, role: kind,
                             labelWidth: kind == .agent ? noteWidth(sid, plan) : 68,
                             note: kind == .agent ? agentNote(sid) : tierNote(row))
                        .position(x: at.x,
                                  y: at.y + (compact && kind == .agent
                                             // Face and note alone: no name line.
                                             ? FleetMap.noteBlock / 2
                                             : FleetMap.portraitDrop(face: edge, note: true,
                                                                     helpers: !compact)))
                }
            }
        }
        .frame(width: side, height: layout.height)
        // Compact keeps every path and label inside the panel.
        .modifier(ClippedWhen(on: compact))
    }

    /// The width of the line under a card agent's face: its own tile's where
    /// it is compact and alone in it.
    private func noteWidth(_ sid: String, _ plan: FleetChartPlan) -> Double {
        guard compact else { return plan.layout.portrait + 16 }
        for (group, frame) in zip(plan.groups, plan.layout.groups)
        where group.sessionIds == [sid] {
            return frame.rect.width - 4
        }
        return plan.layout.portrait + 16
    }

    /// The person at the top of the chart: Androll's portrait in a phosphor
    /// ring, the monogram where the art is missing.
    private var youNode: some View {
        ZStack {
            if let image = Cast.portrait(FleetMap.youSlug) {
                Image(nsImage: image)
                    .interpolation(.high)
                    .resizable()
                    .scaledToFill()
                    .frame(width: FleetMap.youFace, height: FleetMap.youFace)
                    .clipShape(Circle())
            } else {
                Text("Y")
                    .font(Theme.mono(12, weight: .medium))
                    .foregroundStyle(Theme.phosphorBright)
            }
            Circle()
                .stroke(Theme.phosphor.opacity(0.7), lineWidth: 1.5)
                .frame(width: FleetMap.youFace + 3, height: FleetMap.youFace + 3)
        }
        .accessibilityLabel("You")
    }

    /// A card tile's header: the whole title on up to two lines, the short
    /// id, the daemon's figures and its run-health chip, each verbatim.
    @ViewBuilder
    private func tileHeader(_ group: FleetGroup, width: Double) -> some View {
        let card = group.key.isEmpty ? nil : board.cards.first { $0.id == group.key }
        VStack(alignment: .leading, spacing: 1) {
            Text(group.title)
                .font(Theme.mono(9))
                .foregroundStyle(Theme.dim)
                .lineLimit(compact ? 1 : 2)
                .fixedSize(horizontal: false, vertical: true)
            // Compact carries no figures: the Under way list has them.
            if let card, !compact {
                Text(FleetMap.cardTag(card.id))
                    .font(Theme.mono(8))
                    .foregroundStyle(Theme.subtle)
                    .lineLimit(1)
                if let figures = RunFigures.line(card.runFigures) {
                    Text(figures)
                        .font(Theme.mono(8))
                        .foregroundStyle(Theme.dim)
                        .lineLimit(1)
                        .minimumScaleFactor(0.6)
                }
                if let health = card.runHealth {
                    Text(RunHealthLine.chip(health))
                        .font(Theme.mono(8))
                        .foregroundStyle(health.attention ? Theme.attention : Theme.dim)
                        .lineLimit(1)
                        .minimumScaleFactor(0.6)
                        .accessibilityLabel(RunHealthLine.spoken(health))
                }
            }
        }
        .frame(width: width,
               height: compact ? FleetMap.compactTitle : FleetMap.tileHeader,
               alignment: .topLeading)
    }

    /// The line under a card agent's face: its station and the tool running.
    private func agentNote(_ sid: String) -> String {
        guard let call = activity.sessions[sid]?.calls.last(where: { $0.end == .running })
        else { return "" }
        return FleetMap.agentNote(stationLabel: runningStation(sid) ?? "", tool: call.tool)
    }

    /// The note under a Chief, Lead, Support or Delivery face.
    private func tierNote(_ row: SectionRow) -> String {
        FleetMap.tierNote(category: row.category,
                          station: runningStation(row.agent.sessionId) ?? "")
    }

    /// The ring state of a row, from the bucket and the standing error count.
    private func ringState(_ row: SectionRow) -> FleetRingState {
        FleetMap.ringState(category: row.category,
                           errors: activity.sessions[row.agent.sessionId]?.errors ?? 0)
    }

    /// The station label of a running call, for the tiers that draw no paths.
    private func runningStation(_ sid: String) -> String? {
        guard let call = activity.sessions[sid]?.calls.last(where: { $0.end == .running })
        else { return nil }
        if call.station == "you" { return "You" }
        return stations.first { $0.id == call.station }?.label ?? call.station
    }

    private func point(_ id: String, _ plan: FleetChartPlan) -> CGPoint {
        switch FleetMap.anchor(forStation: id, in: plan.rowStations) {
        case .you: return plan.layout.you
        case .station(let sid):
            if let i = plan.rowStations.firstIndex(where: { $0.id == sid }),
               i < plan.layout.stations.count {
                return plan.layout.stations[i]
            }
            return plan.layout.stations.last ?? plan.layout.you
        }
    }

    /// A quadratic curve from `from` to `to`, bowing straight down/up first.
    private func bezier(_ from: CGPoint, _ to: CGPoint, _ p: Double) -> CGPoint {
        let c = CGPoint(x: from.x, y: (from.y + to.y) / 2)
        let u = 1 - p
        return CGPoint(x: u * u * from.x + 2 * u * p * c.x + p * p * to.x,
                       y: u * u * from.y + 2 * u * p * c.y + p * p * to.y)
    }

    private func curve(_ from: CGPoint, _ to: CGPoint) -> Path {
        var path = Path()
        path.move(to: from)
        path.addQuadCurve(to: to, control: CGPoint(x: from.x, y: (from.y + to.y) / 2))
        return path
    }

    /// The point a fraction `p` of the way along a polyline, by length.
    private func along(_ points: [CGPoint], _ p: Double) -> CGPoint {
        guard var last = points.first else { return .zero }
        let legs = zip(points, points.dropFirst()).map { hypot($1.x - $0.x, $1.y - $0.y) }
        var left = max(0, min(1, p)) * legs.reduce(0, +)
        for (i, leg) in legs.enumerated() {
            let to = points[i + 1]
            if left <= leg, leg > 0 {
                let f = left / leg
                return CGPoint(x: last.x + (to.x - last.x) * f, y: last.y + (to.y - last.y) * f)
            }
            left -= leg
            last = to
        }
        return last
    }

    /// Under the Chief's name: where every hand-off edge starts, and its way
    /// to one Lead / Support Agent.
    private func elbow(_ at: CGPoint, _ layout: FleetMapLayout) -> [CGPoint] {
        let busTop = CGPoint(x: layout.chief.x, y: layout.leadBus - 10)
        return [busTop, CGPoint(x: busTop.x, y: layout.leadBus),
                CGPoint(x: at.x, y: layout.leadBus),
                CGPoint(x: at.x, y: at.y - layout.leadPortrait / 2 - 4)]
    }

    /// The Lead / Support Agents a hand-off is lit to.
    private func litLeads(_ plan: FleetChartPlan) -> Set<String> {
        let byId = Dictionary(agents.map { ($0.agent.sessionId, $0) },
                              uniquingKeysWith: { first, _ in first })
        return Set(plan.leadIds.filter { sid in
            guard let row = byId[sid] else { return false }
            return FleetMap.handoffLit(target: activity.handoffs[sid], category: row.category)
        })
    }

    private func face(_ kind: FleetRole, _ layout: FleetMapLayout) -> Double {
        kind == .chief ? FleetMap.chiefFace
            : (kind == .agent ? layout.portrait : layout.leadPortrait)
    }

    /// What flies, and nothing else: the hand-off and call pulses, a card's
    /// glide and a turn's ending ring. Never under Reduce Motion.
    private func drawMoving(_ gc: inout GraphicsContext, plan: FleetChartPlan, t: Double) {
        guard !reduceMotion else { return }
        let layout = plan.layout
        let lit = litLeads(plan)
        for sid in plan.leadIds where lit.contains(sid) {
            guard let at = plan.positions[sid], let seen = handoffSeen[sid], seen > 0
            else { continue }
            let p = FleetMap.pulseProgress(seenAt: seen, now: t)
            guard p < 1 else { continue }
            let dot = along(elbow(at, layout), p)
            gc.fill(Path(ellipseIn: CGRect(x: dot.x - 4, y: dot.y - 4, width: 8, height: 8)),
                    with: .color(Theme.phosphorBright))
        }
        if layout.lanes.count == 4 {
            for stamp in moves {
                let p = FleetMap.pulseProgress(seenAt: stamp.seenAt, now: t,
                                               flight: FleetMap.cardGlide)
                guard p < 1,
                      let a = FleetMap.lanes.firstIndex(of: stamp.move.from),
                      let b = FleetMap.lanes.firstIndex(of: stamp.move.to) else { continue }
                let from = layout.lanes[a], to = layout.lanes[b]
                let centre = CGPoint(x: from.midX + (to.midX - from.midX) * p,
                                     y: from.midY + (to.midY - from.midY) * p)
                let tile = CGRect(x: centre.x - 27, y: centre.y - 7, width: 54, height: 14)
                gc.fill(Path(roundedRect: tile, cornerRadius: 3), with: .color(Theme.bg))
                gc.stroke(Path(roundedRect: tile, cornerRadius: 3),
                          with: .color(Theme.phosphorBright), lineWidth: 1)
                gc.draw(Text(String(stamp.title.prefix(8))).font(Theme.mono(8))
                            .foregroundStyle(Theme.phosphorBright), at: centre)
            }
        }
        for row in agents {
            let sid = row.agent.sessionId
            let kind = plan.roles[sid] ?? .agent
            guard kind == .agent, !FleetMap.waitingLine(category: row.category),
                  let from = plan.positions[sid] else { continue }
            let ink = colour(sid)
            let size = face(kind, layout)
            let start = CGPoint(x: from.x, y: from.y + size / 2 + 4)
            for call in FleetMap.pulsingCalls(category: row.category,
                                              calls: activity.sessions[sid]?.calls ?? []) {
                let p = FleetMap.pulseProgress(seenAt: arrivals[call.seq] ?? 0, now: t)
                guard p < 1 else { continue }
                let at = bezier(start, point(call.station, plan), p)
                gc.fill(Path(ellipseIn: CGRect(x: at.x - 4, y: at.y - 4, width: 8, height: 8)),
                        with: .color(call.end == .failed ? Theme.alarm : ink))
            }
            // A turn ending: one expanding ring.
            if let ended = endedAt[sid], t - ended < 0.8 {
                let grow = (t - ended) / 0.8
                let r = size / 2 + 4 + grow * 18
                gc.stroke(Path(ellipseIn: CGRect(x: from.x - r, y: from.y - r,
                                                 width: r * 2, height: r * 2)),
                          with: .color(ink.opacity(1 - grow)), lineWidth: 1.5)
            }
        }
    }

    /// The chart itself: edges, lanes, tiles, station paths. No clock.
    private func drawStill(_ gc: inout GraphicsContext, plan: FleetChartPlan) {
        let layout = plan.layout

        // You, the Chief Agent and the edge between them.
        var spine = Path()
        spine.move(to: CGPoint(x: layout.you.x, y: layout.you.y + FleetMap.youFace / 2 + 2))
        spine.addLine(to: CGPoint(x: layout.chief.x, y: layout.chief.y - 30))
        gc.stroke(spine, with: .color(Theme.hair), lineWidth: 1)
        if !plan.hasChief {
            gc.stroke(Path(ellipseIn: CGRect(x: layout.chief.x - 24, y: layout.chief.y - 24,
                                             width: 48, height: 48)),
                      with: .color(Theme.hair),
                      style: StrokeStyle(lineWidth: 1, dash: [3, 3]))
        }

        // Hand-off edges: an org-chart bus from under the Chief's name,
        // then one drop to each Lead / Support Agent. Unlit edges first, so a
        // lit one is never painted over.
        let byId = Dictionary(agents.map { ($0.agent.sessionId, $0) },
                              uniquingKeysWith: { first, _ in first })
        let litIds = litLeads(plan)
        for pass in [false, true] {
            for sid in plan.leadIds where litIds.contains(sid) == pass {
                guard let at = plan.positions[sid] else { continue }
                var edge = Path()
                edge.addLines(elbow(at, layout))
                gc.stroke(edge, with: .color(pass ? Theme.phosphor : Theme.hair),
                          lineWidth: pass ? 2 : 1)
            }
        }

        // The board strip: four columns, glides, and the in-progress hairlines.
        for (i, lane) in layout.lanes.enumerated() {
            let n = plan.laneCounts[FleetMap.lanes[i]] ?? 0
            let rect = Path(roundedRect: lane, cornerRadius: 3)
            if n > 0 { gc.fill(rect, with: .color(Theme.phosphor.opacity(0.08))) }
            gc.stroke(rect, with: .color(n > 0 ? Theme.phosphor.opacity(0.5) : Theme.hair),
                      lineWidth: 1)
        }
        // The flow: an arrow in each gap between two lanes.
        for (a, b) in zip(layout.lanes, layout.lanes.dropFirst()) {
            let x = (a.maxX + b.minX) / 2
            var arrow = Path()
            arrow.move(to: CGPoint(x: x - 3, y: a.midY - 4))
            arrow.addLine(to: CGPoint(x: x + 3, y: a.midY))
            arrow.addLine(to: CGPoint(x: x - 3, y: a.midY + 4))
            gc.stroke(arrow, with: .color(Theme.subtle), lineWidth: 1)
        }
        if layout.lanes.count == 4 {
            let inProgress = layout.lanes[2]
            for (group, frame) in zip(plan.groups, layout.groups) where group.column == "in_progress" {
                var line = Path()
                line.move(to: CGPoint(x: inProgress.midX, y: inProgress.maxY))
                line.addLine(to: CGPoint(x: frame.rect.midX, y: frame.rect.minY))
                gc.stroke(line, with: .color(Theme.hair), lineWidth: 1)
            }
        }

        // Group boxes (card tiles): the border turns amber when a member
        // waits on you and coral when one is failing.
        for (group, frame) in zip(plan.groups, layout.groups) {
            let states = group.sessionIds.compactMap { byId[$0] }.map { ringState($0) }
            if let tint = FleetMap.tileTint(states) {
                gc.stroke(Path(roundedRect: frame.rect, cornerRadius: 4),
                          with: .color(FleetRing.colour(tint)), lineWidth: 1)
            } else {
                gc.stroke(Path(roundedRect: frame.rect, cornerRadius: 4),
                          with: .color(Theme.hair),
                          style: StrokeStyle(lineWidth: 1, dash: [3, 3]))
            }
        }

        // Paths, pulses, parked waiters.
        for (i, row) in agents.enumerated() {
            let sid = row.agent.sessionId
            guard let from = plan.positions[sid] else { continue }
            let kind = plan.roles[sid] ?? .agent
            let ink = colour(sid)
            let size = face(kind, layout)
            let activitySession = activity.sessions[sid]
            // Helpers sit on an arc above their parent as small still dots.
            let satelliteR = size / 2 + 3 + FleetRing.lineWidth + 4
            for a in FleetMap.satelliteAngles(count: row.agent.subagentRows.count) {
                gc.fill(Path(ellipseIn: CGRect(x: from.x + satelliteR * cos(a) - 2.5,
                                               y: from.y + satelliteR * sin(a) - 2.5,
                                               width: 5, height: 5)),
                        with: .color(Theme.dim))
            }
            if FleetMap.waitingLine(category: row.category) {
                var park = Path()
                park.move(to: CGPoint(x: from.x, y: from.y - size / 2 - 2))
                park.addLine(to: CGPoint(x: layout.you.x,
                                         y: layout.you.y + FleetMap.youFace / 2 + 2))
                gc.stroke(park, with: .color(Theme.amber), lineWidth: 2)
                continue
            }
            // The Chief, Lead and Support tiers draw no station paths: their
            // current station is a label under the face.
            guard kind == .agent else { continue }
            let start = CGPoint(x: from.x, y: from.y + size / 2 + 4)
            for (station, n) in (activitySession?.stationCounts ?? [:]) {
                let to = point(station, plan)
                gc.stroke(curve(start, to), with: .color(ink.opacity(0.2)),
                          lineWidth: FleetMap.thickness(count: n))
            }
            let calls = FleetMap.pulsingCalls(category: row.category,
                                              calls: activitySession?.calls ?? [])
            for call in calls {
                let to = point(call.station, plan)
                if reduceMotion {
                    // Still mark: the running call's dot sits at its station.
                    if call.end == .running {
                        let dot = CGRect(x: to.x - 4 + Double(i % 5) * 3, y: to.y + 12,
                                         width: 8, height: 8)
                        gc.fill(Path(ellipseIn: dot), with: .color(ink))
                    }
                    continue
                }
                if call.end == .running {
                    gc.stroke(curve(start, to), with: .color(ink.opacity(0.6)), lineWidth: 1)
                }
            }
        }
    }

    /// The stations and the You node's counts, over whatever flies.
    private func drawStations(_ gc: inout GraphicsContext, plan: FleetChartPlan) {
        let layout = plan.layout
        // A `you` count or failure sits beside the You node.
        if let n = plan.counts["you"], n > 0 {
            gc.draw(Text("\(n)").font(Theme.mono(10, weight: .medium))
                        .foregroundStyle(Theme.phosphorBright),
                    at: CGPoint(x: layout.you.x + FleetMap.youFace / 2 + 40, y: layout.you.y))
        }
        if let bad = plan.failed["you"], bad > 0 {
            gc.draw(Text("✕\(bad)").font(Theme.mono(10, weight: .medium))
                        .foregroundStyle(Theme.alarm),
                    at: CGPoint(x: layout.you.x - FleetMap.youFace / 2 - 16, y: layout.you.y))
        }

        // Stations: node, label, count, failed count.
        for (i, station) in plan.rowStations.enumerated() where i < layout.stations.count {
            let p = layout.stations[i]
            let n = plan.counts[station.id] ?? 0
            let node = CGRect(x: p.x - 9, y: p.y - 9, width: 18, height: 18)
            if n > 0 {
                gc.fill(Path(ellipseIn: node), with: .color(Theme.phosphor.opacity(0.25)))
            }
            gc.stroke(Path(ellipseIn: node),
                      with: .color(n > 0 ? Theme.phosphor : Theme.hair), lineWidth: 1)
            gc.draw(Text(station.label).font(Theme.mono(9)).foregroundStyle(Theme.dim),
                    at: CGPoint(x: p.x, y: p.y + 20))
            if n > 0 {
                gc.draw(Text("\(n)").font(Theme.mono(10, weight: .medium))
                            .foregroundStyle(Theme.phosphorBright), at: p)
            }
            if let bad = plan.failed[station.id], bad > 0 {
                gc.draw(Text("✕\(bad)").font(Theme.mono(10, weight: .medium))
                            .foregroundStyle(Theme.alarm),
                        at: CGPoint(x: p.x, y: p.y + 32))
            }
        }
    }

    // MARK: - A portrait

    private func portrait(_ row: SectionRow, size: Double, role: FleetRole,
                          labelWidth: Double, note: String?) -> some View {
        let agent = row.agent
        let ring = ringState(row)
        let name = FleetMap.nodeName(nickname: agent.nickname,
                                     sessionId: agent.sessionId, role: role)
        let ctx = agent.metrics.ctxUsedPct.map { "context \(Int($0.rounded()))%" }
            ?? "context not reported"
        let isWaiting = row.category == .waiting
        let helpers = agent.subagentRows.count
        let helperText = FleetMap.helperLabel(count: helpers, portrait: size)
        return Button { onSelect(row) } label: {
            VStack(spacing: 2) {
                ZStack {
                    FleetRing(state: ring,
                              fill: FleetMap.ringFill(state: ring,
                                                      ctxPercent: agent.metrics.ctxUsedPct),
                              size: size + 6)
                    portraitFace(agent, size: size)
                }
                // A compact card agent has no name line, so the state mark
                // sits on its ring: never colour alone.
                .overlay(alignment: .bottomTrailing) {
                    if compact && role == .agent {
                        StateMarkView(mark: AgentStateMark(bucket: row.category.rawValue), size: 9)
                            .background(Circle().fill(Theme.bg))
                    }
                }
                // The shared state mark beside the name (live categories
                // only); the ring says the state, the mark spells it. A
                // compact card agent is face and station alone.
                if !(compact && role == .agent) {
                    HStack(spacing: 2) {
                        StateMarkView(mark: AgentStateMark(bucket: row.category.rawValue), size: 9)
                        Text(name)
                            .font(Theme.mono(9))
                            .foregroundStyle(selected == row.id ? Theme.phosphorBright : Theme.dim)
                            .lineLimit(1)
                    }
                    .frame(maxWidth: labelWidth)
                    .frame(height: 12)
                    .padding(.top, 4)
                }
                if let note {
                    // Compact drops the arrow: a 70pt tile needs its room.
                    // A finished face points nowhere.
                    Text(note.isEmpty ? " " : compact || row.category == .finished
                         ? note : "→ \(note)")
                        .font(Theme.mono(8))
                        .foregroundStyle(Theme.faint)
                        .lineLimit(1)
                        .frame(maxWidth: labelWidth)
                        .frame(height: 10)
                }
                if !compact {
                    Text(helperText.isEmpty ? " " : helperText)
                        .font(Theme.mono(8))
                        .foregroundStyle(Theme.subtle)
                        .lineLimit(1)
                        .frame(maxWidth: labelWidth)
                        .frame(height: 10)
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel("\(Self.rolePrefix(role))\(name), \(stateWord(row))"
                            + (isWaiting ? ", needs you" : "")
                            + (helpers > 0 ? ", \(helpers) helpers" : ""))
        .accessibilityValue(ctx)
    }

    /// The word spoken for a face (`FleetMap.stateWord`).
    private func stateWord(_ row: SectionRow) -> String {
        FleetMap.stateWord(category: row.category,
                           errors: activity.sessions[row.agent.sessionId]?.errors ?? 0)
    }

    private static func rolePrefix(_ role: FleetRole) -> String {
        switch role {
        case .chief: return "Chief Agent, "
        case .lead: return "Lead Agents, "
        case .support: return "Support Agents, "
        case .delivery: return "Delivery Agent, "
        case .agent: return ""
        }
    }

    @ViewBuilder
    private func portraitFace(_ agent: Agent, size: Double) -> some View {
        let slug = Cast.character(for: agent)
        if let image = Cast.portrait(slug) {
            Image(nsImage: image)
                .interpolation(.high)
                .resizable()
                .scaledToFill()
                .frame(width: size, height: size)
                .clipShape(Circle())
                .opacity(AvatarView.portraitDim)
        } else {
            Text(AvatarView.initial(of: slug))
                .font(Theme.mono(size * 0.4, weight: .medium))
                .foregroundStyle(Theme.faint)
                .frame(width: size, height: size)
                .background(Circle().fill(Theme.bg))
        }
    }
}

/// The few lines under the map: who did what, newest first. Plain text, so a
/// screen reader reads each row as it is.
struct FleetFeed: View {
    let rows: [FleetFeedRow]
    let labels: [String: String]
    /// Card moves, newest first (`FleetMap.moveLines`).
    var moves: [String] = []
    /// The compact Map's cap on lines; nil draws them all under RECENT.
    var maxRows: Int? = nil
    /// The newest move happened just now.
    var freshMove = false

    /// How long a card move holds the compact Map's one line.
    static let moveFreshFor: Double = 8

    static func moveIsFresh(seenAt: Double, now: Double) -> Bool {
        seenAt > 0 && now - seenAt < moveFreshFor
    }

    /// The capped feed's lines: a running call first, then a move while it
    /// is fresh, then the newest call, then an old move for want of calls.
    static func capped(moves: [String], rows: [FleetFeedRow], freshMove: Bool,
                       cap: Int) -> (moves: [String], rows: [FleetFeedRow]) {
        let running = rows.filter { $0.end == .running }
        let others = rows.filter { $0.end != .running }
        let shownMoves = running.isEmpty && (freshMove || rows.isEmpty)
            ? Array(moves.prefix(cap)) : []
        return (shownMoves, Array((running + others).prefix(max(0, cap - shownMoves.count))))
    }

    var body: some View {
        let shown = maxRows.map {
            Self.capped(moves: moves, rows: rows, freshMove: freshMove, cap: $0)
        } ?? (moves: moves, rows: rows)
        let shownMoves = shown.moves
        let shownRows = shown.rows
        return VStack(alignment: .leading, spacing: 3) {
            if maxRows == nil {
                HStack(spacing: 6) {
                    Text("RECENT")
                        .font(Theme.mono(9, weight: .medium))
                        .foregroundStyle(Theme.faint)
                    Rectangle().fill(Theme.hair).frame(height: 1)
                }
                .padding(.bottom, 3)
            }
            if moves.isEmpty && rows.isEmpty {
                Text("No calls yet")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
            }
            ForEach(Array(shownMoves.enumerated()), id: \.offset) { _, line in
                Text(line)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.dim)
                    .lineLimit(1)
            }
            ForEach(Array(shownRows.enumerated()), id: \.offset) { _, row in
                let ink = row.end == .failed ? Theme.alarm
                    : row.end == .running ? Theme.phosphorBright : Theme.dim
                HStack(spacing: 6) {
                    Text(row.symbol)
                        .frame(width: 8, alignment: .leading)
                    Text(row.name)
                        .lineLimit(1)
                        .frame(width: 64, alignment: .leading)
                    Text(labels[row.station] ?? row.station)
                        .foregroundStyle(row.station == "you" ? Theme.amber : ink)
                        .lineLimit(1)
                        .frame(width: 44, alignment: .leading)
                    Text(FleetMap.shortTool(row.tool)
                         + (row.extra > 0 ? " +\(row.extra)" : ""))
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Spacer(minLength: 0)
                }
                .font(Theme.mono(10))
                .foregroundStyle(ink)
                .accessibilityElement(children: .combine)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 16)
        .padding(.top, 6)
    }
}

/// Clips the chart to its own frame where asked (the compact Map).
private struct ClippedWhen: ViewModifier {
    let on: Bool

    func body(content: Content) -> some View {
        if on {
            content.clipped()
        } else {
            content
        }
    }
}
