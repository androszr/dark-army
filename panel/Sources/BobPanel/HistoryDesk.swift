import Foundation

// The History tab's arithmetic beyond the money: the four tiles, the chart's
// scale and average, the chosen day's cards, the findings and the panels
// below. No SwiftUI and no daemon — a report and the two ledger pictures go
// in and the layout's content comes back already decided. The money itself
// is `LedgerFold`'s (and through it `LedgerWeek`'s), never recomputed here.

/// One local day as the chart and the day panel read it.
struct DeskDay: Equatable, Identifiable {
    var id: String { day }
    var day = ""
    var weekday = ""
    var dayNumber = ""
    var claude: Double = 0
    var grok: Double = 0
    var codex: Double = 0
    /// The day's token cost; the reported dollar is beside it, never in it.
    var token: Double = 0
    var reported: Double?
    var anyToken = false
    var unknown = false
    var figure = ""
    var tokensOut = 0
    var cardCount = 0
    var waitSeconds: Double = 0
    var waitSpans = 0
    /// The leftover sessions' money, "other $3.00", when there is any.
    var otherLine: String?

    /// The chart's value for a lens. Waiting is seconds; the cards lens
    /// counts the cards that started their first run that day.
    func value(_ lens: LedgerLens) -> Double {
        switch lens {
        case .spent: return token
        case .tokens: return Double(tokensOut)
        case .time: return Double(cardCount)
        case .waiting: return waitSeconds
        }
    }
}

struct DeskTile: Equatable, Identifiable {
    var id: String { lens.rawValue }
    var lens: LedgerLens
    var label = ""
    var value = ""
    var sub = ""
    var series: [Double] = []
    /// Waiting on you is the one amber tile: amber is "your turn", never money.
    var amber = false
}

struct DeskPhase: Equatable {
    var name = ""
    var cost: Double?
    var text = ""
}

/// A card as the day panel and the leaderboard draw it.
struct DeskCard: Equatable, Identifiable {
    var id = ""
    var title = ""
    var who = ""
    var project = ""
    var model = ""
    var day = ""
    /// The board column now, "in progress" for `in_progress`; empty when the
    /// card is no longer on the board.
    var column = ""
    /// Nil is cost unknown, never $0.00.
    var token: Double?
    var figure = ""
    var tokensOut: Int?
    var runs = 0
    var reported: Double?
    var models: [String] = []
    var phases: [DeskPhase] = []
    /// Share of the largest card in the list it sits in.
    var share: Double = 0
    var manual = false
    /// `claude --resume <id>` when exactly one session carries the card.
    var resume: String?
}

struct DeskInsight: Equatable, Identifiable {
    enum Go: Equatable {
        case none
        case day(String)
        case card(day: String, id: String)
    }
    var id: String { kicker }
    var kicker = ""
    var lead = ""
    var rest = ""
    var warn = false
    var go: Go = .none
    var goLabel = ""
}

/// One row of *By project*, *By model* or *Helpers*.
struct DeskBar: Equatable, Identifiable {
    var id: String
    var name = ""
    var root = ""
    var value = ""
    var detail = ""
    var share: Double = 0
}

struct DeskLimits: Equatable {
    var fiveHour = "—"
    var sevenDay = "—"
    var burn = "—"
    var full = 0
    var pressure: LimitPressure.Picture?
}

struct DeskPicture: Equatable {
    var days: [DeskDay] = []
    var tiles: [DeskTile] = []
    /// Axis ticks, bottom to top: 0, half, the nice-rounded maximum.
    var ticks: [Double] = [0, 0.5, 1]
    var axisMax: Double = 1
    /// The mean over days the lens has anything on; nil when none has.
    var average: Double?
    var selected = ""
    var dayCards: [DeskCard] = []
    var dayOnBoard: Double = 0
    var dayOff: Double = 0
    var leaderboard: [DeskCard] = []
    var leaderCount = 0
    var insights: [DeskInsight] = []
    var projects: [DeskBar] = []
    var models: [DeskBar] = []
    var helpers: [DeskBar] = []
    var skills: [DeskBar] = []
    var helperScope = ""
    /// Turns per hour of day, 24 slots, and the busiest hour (nil when none).
    var hours: [Int] = Array(repeating: 0, count: 24)
    var peakHour: Int?
    var limits = DeskLimits()
    var footnote = ""

    var selectedIndex: Int? { days.firstIndex { $0.day == selected } }
    var selectedDay: DeskDay? { selectedIndex.map { days[$0] } }
}

enum HistoryDesk {
    static let dash = LedgerFold.dash
    static let leaderLimit = 12

    // MARK: - The scale

    /// The smallest "nice" number at or above `value`: 1, 1.5, 2, 2.5, 3, 4,
    /// 5, 6, 8 or 10 of a power of ten. Zero or less is 1, so an empty chart
    /// still has a scale.
    static func niceMax(_ value: Double) -> Double {
        guard value > 0 else { return 1 }
        let power = pow(10, floor(log10(value)))
        for step in [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10] where step * power >= value - 1e-9 {
            return step * power
        }
        return 10 * power
    }

    static func ticks(max top: Double) -> [Double] { [0, top / 2, top] }

    /// A tick or a hover figure in the lens's own words.
    static func axisLabel(_ value: Double, lens: LedgerLens) -> String {
        switch lens {
        case .spent: return money(value)
        case .tokens: return Format.count(Int(value.rounded()))
        case .time: return String(Int(value.rounded()))
        case .waiting: return Format.duration(value)
        }
    }

    /// Dollars at the axis's precision: cents under a hundred, whole above.
    static func money(_ value: Double) -> String {
        if value >= 1000 { return String(format: "$%.1fk", value / 1000) }
        if value >= 100 { return String(format: "$%.0f", value) }
        return LedgerWeek.usd(value)
    }

    /// The mean of the days the lens has anything on. Nil when none has, so
    /// no average line is drawn through nothing.
    static func average(_ days: [DeskDay], lens: LedgerLens) -> Double? {
        let active = days.map { $0.value(lens) }.filter { $0 > 0 }
        guard !active.isEmpty else { return nil }
        return active.reduce(0, +) / Double(active.count)
    }

    /// The next day in `keys` from `current`, `step` along, or nil at an end.
    static func step(_ keys: [String], from current: String, by step: Int) -> String? {
        guard let index = keys.firstIndex(of: current) else {
            return step < 0 ? keys.last : keys.first
        }
        let next = index + step
        return keys.indices.contains(next) ? keys[next] : nil
    }

    // MARK: - The fold

    static func fold(report: HistoryReport,
                     spent: LedgerPicture,
                     tokens: LedgerPicture,
                     projects: [BoardProject],
                     boardCards: [BoardCard],
                     lens: LedgerLens,
                     claude: Bool,
                     grok: Bool,
                     selectedDay: String,
                     query: String,
                     calendar: Calendar = .current) -> DeskPicture {
        let columns = Dictionary(boardCards.map { ($0.id, $0.column) },
                                 uniquingKeysWith: { first, _ in first })
        let base = prepare(report: report, spent: spent, tokens: tokens,
                           projects: projects, columns: columns,
                           claude: claude, grok: grok, calendar: calendar)
        return select(base, lens: lens, selectedDay: selectedDay, query: query)
    }

    /// Everything a day, a lens or a search does not change — the costly part
    /// of the fold, folded once per report and filter (`HistoryFoldCache`,
    /// `plans/2026-12-05-history-speed.md`). `select` finishes it per click.
    struct Base {
        fileprivate(set) var desk = DeskPicture()
        fileprivate var cards: [String: DeskCard] = [:]
        fileprivate var ranked: [DeskCard] = []
        fileprivate var leaderCount = 0
        fileprivate var spentDays: [LedgerDayColumn] = []
    }

    /// The board columns the desk reads, by card id: all it needs of the
    /// board's cards, so a card's figures moving does not refold History.
    static func boardColumns(_ cards: [BoardCard]) -> [String: String] {
        Dictionary(cards.map { ($0.id, $0.column) }, uniquingKeysWith: { first, _ in first })
    }

    /// The chosen day's cards, the chart's scale for the lens and the
    /// leaderboard's search, on top of a prepared base. Cheap: a day click
    /// runs this alone.
    static func select(_ base: Base, lens: LedgerLens, selectedDay: String,
                       query: String) -> DeskPicture {
        var desk = base.desk
        desk.selected = desk.days.contains { $0.day == selectedDay }
            ? selectedDay : (desk.days.last?.day ?? "")
        let top = niceMax(desk.days.map { $0.value(lens) }.max() ?? 0)
        desk.axisMax = top
        desk.ticks = ticks(max: top)
        desk.average = average(desk.days, lens: lens)
        desk.dayCards = dayCards(spentDays: base.spentDays, day: desk.selected,
                                 cards: base.cards)
        let onBoard = desk.dayCards.reduce(0) { $0 + ($1.token ?? 0) }
        desk.dayOnBoard = onBoard
        desk.dayOff = max((desk.selectedDay?.token ?? 0) - onBoard, 0)
        let needle = query.trimmingCharacters(in: .whitespaces).lowercased()
        let matching = base.ranked.filter {
            needle.isEmpty || $0.title.lowercased().contains(needle)
                || $0.project.lowercased().contains(needle)
        }
        desk.leaderCount = base.leaderCount
        desk.leaderboard = share(Array(matching.prefix(leaderLimit)))
        return desk
    }

    static func prepare(report: HistoryReport,
                        spent: LedgerPicture,
                        tokens: LedgerPicture,
                        projects: [BoardProject],
                        columns: [String: String],
                        claude: Bool,
                        grok: Bool,
                        calendar: Calendar = .current) -> Base {
        var desk = DeskPicture()
        let waiting = Dictionary(report.waiting.byDay.map { ($0.day, $0) },
                                 uniquingKeysWith: { first, _ in first })
        let cards = cardIndex(report: report, claude: claude, grok: grok,
                              projects: projects, columns: columns,
                              calendar: calendar)

        desk.days = spent.days.enumerated().map { index, column in
            var day = DeskDay()
            day.day = column.day
            day.weekday = column.weekday
            day.dayNumber = column.dayNumber
            day.claude = column.claudeToken
            day.grok = column.grokToken
            day.codex = column.codexToken
            day.token = column.token
            day.reported = column.reported
            day.anyToken = column.anyToken
            day.unknown = column.unknown
            day.figure = column.figure
            day.cardCount = column.cards.count
            day.otherLine = column.otherLine
            if tokens.days.indices.contains(index) {
                day.tokensOut = Int(tokens.days[index].magnitude)
            }
            if let wait = waiting[column.day] {
                day.waitSeconds = wait.totalSeconds
                day.waitSpans = wait.spans
            }
            return day
        }

        let rangeCards = spent.days.flatMap(\.cards).compactMap { cards[$0.id] }
        desk.tiles = tiles(report: report, spent: spent, tokens: tokens,
                           days: desk.days, cards: rangeCards, columns: columns)
        let ranked = rangeCards.sorted { ($0.token ?? -1) > ($1.token ?? -1) }

        let scoped = report.effectiveness.root.isEmpty
        let helperList = helperSource(report)
        desk.helperScope = scoped ? "every project on this Mac"
            : "this project's sessions"
        desk.helpers = helpers(helperList)
        desk.skills = skills(report.bySkill)
        desk.insights = insights(days: desk.days, cards: ranked,
                                 helpers: helperList, report: report)
        desk.projects = projectBars(projects: projects, report: report, calendar: calendar,
                                    claude: claude, grok: grok)
        desk.models = modelBars(report.byModel, claude: claude, grok: grok)
        for hour in report.hourly where (0..<24).contains(hour.hour) {
            desk.hours[hour.hour] = hour.turns
        }
        if let peak = desk.hours.max(), peak > 0 {
            desk.peakHour = desk.hours.firstIndex(of: peak)
        }
        desk.limits = limits(report.limits)
        desk.footnote = footnote(report)
        return Base(desk: desk, cards: cards, ranked: ranked,
                    leaderCount: rangeCards.count, spentDays: spent.days)
    }

    // MARK: - Cards

    /// The helpers the desk may draw: the project-narrowed list under a
    /// project, the machine-wide list only with none chosen. The machine-wide
    /// list is never drawn under a project caption.
    static func helperSource(_ report: HistoryReport) -> [HistoryAgent] {
        report.effectiveness.root.isEmpty ? report.byAgent : report.effectiveness.agents
    }

    private static func cardIndex(report: HistoryReport, claude: Bool, grok: Bool,
                                  projects: [BoardProject], columns: [String: String],
                                  calendar: Calendar) -> [String: DeskCard] {
        var out: [String: DeskCard] = [:]
        for card in report.effectiveness.cards {
            guard let work = LedgerWeek.work(card: LedgerFold.weekCard(card), claude: claude,
                                             grok: grok, calendar: calendar)
            else { continue }
            let on = card.sessions.filter {
                LedgerWeek.sessionOn(LedgerFold.weekSession($0), claude: claude, grok: grok)
            }
            var line = DeskCard()
            line.id = card.cardId
            line.title = card.title.isEmpty ? dash : card.title
            line.who = card.who
            line.project = projects.first { $0.root == card.root }?.name ?? ""
            line.day = work.day
            line.column = columnWords(columns[card.cardId])
            line.token = work.anyTokenCost ? work.tokenCost : nil
            line.reported = work.reported
            line.figure = figure(token: line.token, reported: work.reported)
            line.runs = on.count
            let outs = on.compactMap(\.outputTokens)
            line.tokensOut = outs.isEmpty ? nil : outs.reduce(0, +)
            var seen: [String] = []
            for model in on.compactMap(\.model) where !model.isEmpty && !seen.contains(model) {
                seen.append(model)
            }
            line.models = seen
            line.model = seen.first ?? ""
            line.phases = phases(on)
            line.manual = card.manualCheckOutstanding
            let named = card.sessions.filter { !$0.sessionId.isEmpty }
            if named.count == 1, named[0].provider == "claude" || named[0].provider == "grok" {
                line.resume = "\(named[0].provider) --resume \(named[0].sessionId)"
            }
            out[card.cardId] = line
        }
        return out
    }

    /// Money per phase in the order the card ran them, one entry per phase.
    private static func phases(_ sessions: [HistoryOutcomeSession]) -> [DeskPhase] {
        var order: [String] = []
        var cost: [String: Double] = [:]
        for session in sessions {
            let name = session.phase.isEmpty ? "run" : session.phase
            if !order.contains(name) { order.append(name) }
            if let value = session.tokenCostUsd { cost[name, default: 0] += value }
        }
        return order.map { name in
            let value = cost[name]
            return DeskPhase(name: name, cost: value,
                             text: value.map { Format.usd($0) } ?? dash)
        }
    }

    static func columnWords(_ column: String?) -> String {
        guard let column, !column.isEmpty else { return "" }
        return column.replacingOccurrences(of: "_", with: " ")
    }

    /// The token cost and, beside it, what was reported — never summed. No
    /// token cost is a dash, never $0.00.
    static func figure(token: Double?, reported: Double?) -> String {
        let lead = token.map { Format.usd($0) } ?? dash
        guard let reported else { return lead }
        return "\(lead) · \(LedgerWeek.reportedWords(reported))"
    }

    private static func dayCards(spentDays: [LedgerDayColumn], day: String,
                                 cards: [String: DeskCard]) -> [DeskCard] {
        guard let column = spentDays.first(where: { $0.day == day }) else { return [] }
        let list = column.cards.compactMap { line -> DeskCard? in
            guard var card = cards[line.id] else { return nil }
            card.day = day
            return card
        }.sorted { ($0.token ?? -1) > ($1.token ?? -1) }
        return share(list)
    }

    private static func share(_ list: [DeskCard]) -> [DeskCard] {
        let peak = list.compactMap(\.token).max() ?? 0
        return list.map { card in
            var next = card
            next.share = peak > 0 ? (card.token ?? 0) / peak : 0
            return next
        }
    }

    // MARK: - Tiles

    private static func tiles(report: HistoryReport, spent: LedgerPicture,
                              tokens: LedgerPicture, days: [DeskDay],
                              cards: [DeskCard], columns: [String: String]) -> [DeskTile] {
        var cost = DeskTile(lens: .spent)
        cost.label = "Token cost"
        cost.value = spent.spent
        cost.sub = spent.reported.map { "\($0) reported" } ?? "counted tokens at list price"
        cost.series = days.map(\.token)

        var out = DeskTile(lens: .tokens)
        out.label = "Tokens out"
        out.value = tokens.tokens
        let active = days.filter { $0.tokensOut > 0 }.count
        out.sub = active == 1 ? "over 1 active day" : "over \(active) active days"
        out.series = days.map { Double($0.tokensOut) }

        var worked = DeskTile(lens: .time)
        worked.label = "Cards worked"
        worked.value = String(cards.count)
        let done = cards.filter { $0.column == "done" }.count
        worked.sub = "\(done) now done"
        worked.series = days.map { Double($0.cardCount) }

        var wait = DeskTile(lens: .waiting)
        wait.label = "Waiting on you"
        let waited = days.reduce(0) { $0 + $1.waitSeconds }
        let asks = days.reduce(0) { $0 + $1.waitSpans }
        wait.value = Format.duration(waited)
        wait.sub = asks == 0 ? "no asks"
            : "\(asks) ask\(asks == 1 ? "" : "s") · median \(Format.duration(report.waiting.medianSeconds))"
        wait.series = days.map(\.waitSeconds)
        wait.amber = true
        return [cost, out, worked, wait]
    }

    // MARK: - Findings

    private static func insights(days: [DeskDay], cards: [DeskCard],
                                 helpers: [HistoryAgent], report: HistoryReport) -> [DeskInsight] {
        var out: [DeskInsight] = []
        let active = days.filter { $0.token > 0 }
        if let busiest = active.max(by: { $0.token < $1.token }), active.count >= 2 {
            let mean = active.reduce(0) { $0 + $1.token } / Double(active.count)
            var item = DeskInsight(kicker: "Busiest day")
            item.lead = LedgerWeek.label(busiest.day, calendar: .current)
            item.rest = " cost \(Format.usd(busiest.token)), "
                + String(format: "%.1f", busiest.token / max(mean, 0.0001))
                + "× a typical working day."
            item.go = .day(busiest.day)
            item.goLabel = "Open the day"
            out.append(item)
        }
        if let big = cards.first(where: { ($0.token ?? 0) > 0 }), let cost = big.token {
            var item = DeskInsight(kicker: "Costliest card")
            item.lead = big.title.count > 70 ? String(big.title.prefix(68)) + "…" : big.title
            item.rest = ": \(Format.usd(cost)) over \(big.runs) run\(big.runs == 1 ? "" : "s")."
            item.go = .card(day: big.day, id: big.id)
            item.goLabel = "Show it"
            out.append(item)
        }
        let priced = helpers.filter { $0.dispatches >= 5 && $0.costUsd != nil }
        if let dear = priced.max(by: { per($0) < per($1) }) {
            var item = DeskInsight(kicker: "Priciest helper")
            item.lead = dear.name
            item.rest = " costs \(Format.usd(per(dear))) a dispatch, across "
                + "\(dear.dispatches) dispatches (\(Format.usd(dear.costUsd ?? 0)))."
            out.append(item)
        }
        if report.waiting.longestSeconds > 0 {
            var item = DeskInsight(kicker: "Longest wait")
            item.lead = Format.duration(report.waiting.longestSeconds)
            item.rest = " passed before one ask was answered; the median wait was "
                + "\(Format.duration(report.waiting.medianSeconds)) across "
                + "\(report.waiting.spans) asks."
            item.warn = true
            out.append(item)
        }
        return out
    }

    private static func per(_ agent: HistoryAgent) -> Double {
        (agent.costUsd ?? 0) / Double(max(agent.dispatches, 1))
    }

    // MARK: - The panels below

    /// Every board project with what its cards cost in this payload. The
    /// report is per project once one is chosen, so the others keep their
    /// name and no figure — not $0.00.
    private static func projectBars(projects: [BoardProject], report: HistoryReport,
                                    calendar: Calendar, claude: Bool,
                                    grok: Bool) -> [DeskBar] {
        var rows: [DeskBar] = []
        var peak = 0.0
        for project in projects where !project.root.isEmpty {
            let mine = report.effectiveness.cards.filter { $0.root == project.root }
            var cost = 0.0
            var any = false
            for card in mine {
                if let work = LedgerWeek.work(card: LedgerFold.weekCard(card), claude: claude,
                                              grok: grok, calendar: calendar),
                   work.anyTokenCost {
                    any = true
                    cost += work.tokenCost
                }
            }
            var row = DeskBar(id: project.root)
            row.name = project.name.isEmpty ? project.root : project.name
            row.root = project.root
            row.value = mine.isEmpty ? "" : (any ? Format.usd(cost) : "cost unknown")
            row.detail = mine.isEmpty ? "" : "\(mine.count) card\(mine.count == 1 ? "" : "s")"
            row.share = any ? cost : -1
            peak = max(peak, cost)
            rows.append(row)
        }
        rows.sort { lhs, rhs in
            if lhs.share != rhs.share { return lhs.share > rhs.share }
            return lhs.name < rhs.name
        }
        return rows.prefix(8).map { row in
            var next = row
            next.share = peak > 0 ? max(row.share, 0) / peak : 0
            return next
        }
    }

    private static func modelBars(_ models: [HistoryModel], claude: Bool,
                                  grok: Bool) -> [DeskBar] {
        let shown = models.filter { model in
            let isGrok = model.model.lowercased().hasPrefix("grok")
            return isGrok ? grok : claude || !model.model.lowercased().hasPrefix("claude")
        }
        let priced = shown.compactMap(\.costUsd).filter { $0 > 0 }
        let total = priced.reduce(0, +)
        return shown
            .sorted { ($0.costUsd ?? -1) > ($1.costUsd ?? -1) }
            .prefix(6)
            .map { model in
                var row = DeskBar(id: model.model)
                row.name = Format.model(model.model)
                if let cost = model.costUsd {
                    row.value = Format.usd(cost)
                    row.share = total > 0 ? cost / total : 0
                    row.detail = total > 0 ? "\(Int((cost / total * 100).rounded()))%" : ""
                } else {
                    row.value = dash
                }
                return row
            }
    }

    private static func helpers(_ agents: [HistoryAgent]) -> [DeskBar] {
        agents
            .sorted { ($0.costUsd ?? -1) > ($1.costUsd ?? -1) }
            .prefix(7)
            .map { agent in
                var row = DeskBar(id: agent.name)
                row.name = agent.name
                row.value = agent.costUsd.map { Format.usd($0) } ?? dash
                row.detail = "\(agent.dispatches) run\(agent.dispatches == 1 ? "" : "s")"
                    + (agent.costUsd == nil ? "" : " · \(Format.usd(per(agent))) per run")
                return row
            }
    }

    /// The Skills box: the dearest skills first, each as an estimated cost per
    /// run. Dollars are estimated from tokens, so the caption says so; a skill
    /// with nothing priced shows a dash, never $0. When the text changed, the
    /// newest version's change against the one before is words, not tint.
    static func skills(_ rows: [HistorySkill]) -> [DeskBar] {
        rows
            .sorted { ($0.estimatedCostUsd ?? -1) > ($1.estimatedCostUsd ?? -1) }
            .prefix(7)
            .map { row in
                var bar = DeskBar(id: row.skill)
                bar.name = row.skill
                bar.value = row.meanCostUsd.map { "\(Format.usd($0)) per run" } ?? dash
                var detail = "\(row.invocations) run\(row.invocations == 1 ? "" : "s")"
                    + " · \(row.agent) by agent · \(row.typed) typed"
                if row.versions.count > 1 {
                    if let change = row.changePct {
                        let sign = change < 0 ? "−" : "+"
                        detail += " · newest \(sign)\(abs(change))% vs before"
                    } else {
                        detail += " · \(row.versions.count) versions"
                    }
                }
                bar.detail = detail
                return bar
            }
    }

    /// Current values are the newest point that carries each window; the
    /// times at 100% are rises into a full window, not samples sitting there.
    static func limits(_ limits: HistoryLimits) -> DeskLimits {
        var out = DeskLimits()
        out.pressure = limits.pressure()
        let points = limits.series.sorted { $0.ts < $1.ts }
        if let five = points.last(where: { $0.fiveHourPct != nil })?.fiveHourPct {
            out.fiveHour = "\(Int(five.rounded()))%"
        }
        if let seven = points.last(where: { $0.sevenDayPct != nil })?.sevenDayPct {
            out.sevenDay = "\(Int(seven.rounded()))%"
        }
        if let burn = limits.burnPctPerHour {
            out.burn = String(format: "%.1f%%/h", burn)
        }
        var inside = false
        for point in points {
            guard let five = point.fiveHourPct else { continue }
            if five >= 99 {
                if !inside { out.full += 1 }
                inside = true
            } else {
                inside = false
            }
        }
        return out
    }

    private static func footnote(_ report: HistoryReport) -> String {
        var text = "Token cost is counted tokens at each provider's list price; "
            + "\"reported\" is what a provider said a session cost, shown beside it "
            + "and never added in."
        let unpriced = report.totals.unpricedSessions
        if unpriced > 0 {
            text += " \(unpriced) session\(unpriced == 1 ? "" : "s") could not be priced."
        }
        return text
    }
}
