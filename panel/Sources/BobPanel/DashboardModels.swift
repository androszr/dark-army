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
    var ramPct: Int? = nil
    var pingMs: Int? = nil
    var online = false

    enum CodingKeys: String, CodingKey {
        case available, online
        case cpuPct = "cpu_pct"
        case ramPct = "ram_pct"
        case pingMs = "ping_ms"
    }

    init() {}

    init(available: Bool, cpuPct: Int?, ramPct: Int?, pingMs: Int?, online: Bool) {
        self.available = available
        self.cpuPct = cpuPct
        self.ramPct = ramPct
        self.pingMs = pingMs
        self.online = online
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        cpuPct = c.maybe(.cpuPct)
        ramPct = c.maybe(.ramPct)
        pingMs = c.maybe(.pingMs)
        online = c.value(.online, false)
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

/// The dashboard's rules, Foundation-only so a test can table them. The
/// view draws these and decides none of them.
enum DashboardRules {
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

    /// CPU, memory, internet and battery, in that order. Unmeasured is a
    /// dash; an older daemon (`available` false) draws no gauges at all.
    static func gauges(vitals: VitalsSection, power: PowerSection) -> [Gauge] {
        var out: [Gauge] = []
        if vitals.available {
            out.append(percentGauge("cpu", vitals.cpuPct))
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
        let count: Int
        /// Amber: work is stuck here waiting on a person, or nothing is
        /// running while planned work waits.
        let warn: Bool
        let note: String
    }

    /// Prep → Backlog → In progress → Done, from the card columns. `ready`
    /// is Backlog's older id (`Board.todoCount`'s rule).
    static func stages(columns: [String]) -> [Stage] {
        var counts: [String: Int] = [:]
        for column in columns {
            counts[column == "ready" ? "backlog" : column, default: 0] += 1
        }
        let prep = counts["prep"] ?? 0
        let backlog = counts["backlog"] ?? 0
        let running = counts["in_progress"] ?? 0
        let done = counts["done"] ?? 0
        return [
            Stage(column: "prep", name: "Prep", count: prep, warn: false,
                  note: "to refine into a plan"),
            Stage(column: "backlog", name: "Backlog", count: backlog, warn: false,
                  note: "planned, ready to START"),
            Stage(column: "in_progress", name: "In progress", count: running,
                  warn: running == 0 && backlog > 0,
                  note: running == 0 && backlog > 0 ? "idle while Backlog waits" : "assistants on cards"),
            Stage(column: "done", name: "Done", count: done, warn: done > 0,
                  note: done > 0 ? "awaiting your review" : "nothing to review"),
        ]
    }

    /// The spend tile's figure and line: `$31.83` and `$60/h now`; a dash
    /// when unmeasured.
    static func spend(_ figures: FleetFigures) -> (value: String, line: String) {
        let value = figures.costUsd.map { String(format: "$%.2f", $0) } ?? "—"
        var line = "not measured yet"
        if let rate = figures.costUsdHour {
            line = String(format: "$%.0f/h now", rate)
            if let k = figures.tokensK {
                line += k >= 1000 ? String(format: " · %.1fM tokens", Double(k) / 1000)
                                  : " · \(k)k tokens"
            }
        }
        return (value, line)
    }

    /// The live pulse's state: green and beating while the daemon answers
    /// and something works; steady green when connected and quiet; red when
    /// the daemon is gone.
    enum Pulse: Equatable { case live, quiet, offline }

    static func pulse(connected: Bool, working: Int) -> Pulse {
        guard connected else { return .offline }
        return working > 0 ? .live : .quiet
    }
}
