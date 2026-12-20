import Foundation

// What the History page's lower panels read: By project, By model, Helpers,
// Skills, Rhythm and Limits, and the footnote. No SwiftUI and no daemon — a
// report goes in and the panels' content comes back already decided. The
// money itself is `LedgerFold`'s (and through it `LedgerWeek`'s), never
// recomputed here; the page's headline, figures, chart and to-do list are the
// daemon's (`Insights`, `docs/context-panel.md`, *History*).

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

/// What the panels under the insights draw.
struct DeskPicture: Equatable {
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
}

enum HistoryDesk {
    static let dash = LedgerFold.dash

    static func prepare(report: HistoryReport,
                        projects: [BoardProject],
                        claude: Bool,
                        grok: Bool,
                        calendar: Calendar = .current) -> DeskPicture {
        var desk = DeskPicture()
        let scoped = report.effectiveness.root.isEmpty
        let helperList = helperSource(report)
        desk.helperScope = scoped ? "every project on this Mac"
            : "this project's sessions"
        desk.helpers = helpers(helperList)
        desk.skills = skills(report.bySkill)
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
        return desk
    }


    /// The helpers the desk may draw: the project-narrowed list under a
    /// project, the machine-wide list only with none chosen. The machine-wide
    /// list is never drawn under a project caption.
    static func helperSource(_ report: HistoryReport) -> [HistoryAgent] {
        report.effectiveness.root.isEmpty ? report.byAgent : report.effectiveness.agents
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
