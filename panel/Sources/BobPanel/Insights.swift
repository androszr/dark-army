import Foundation

// History's insights, shared by the Mac and the phone.
//
// Everything from the `enum Insights {` line down is copied byte for byte into
// `ios/BobPhone/Insights.swift` and pinned by `host/tests/test_insights_pin.py`:
// edit both copies together, never one. The daemon composes the picture
// (`host/dark_army_daemon/insights.py`) and both clients draw its words and
// numbers verbatim; nothing here re-derives a figure. Every model decodes
// through `c.value` / `c.maybe` so one absent key never blanks the page.

/// The insights answer's models and the chart's pure geometry. Foundation only
/// — no views, no theme.
enum Insights {
    struct Report: Decodable, Equatable {
        var available = false
        var reason = ""
        var range = "30d"
        var rangeDays = 30
        var from = ""
        var to = ""
        var generatedAt: Double = 0
        var scope = ""
        var headline = ""
        var headlineKind = ""
        var sub = ""
        var figures: [Figure] = []
        var chart = Chart()
        var findings: [Finding] = []
        var breakdown = Breakdown()
        var tokens = Tokens()
        var footnote = ""
        var tokensKeptSince = ""
        var truncated = false

        init() {}

        enum CodingKeys: String, CodingKey {
            case available, reason, range, from, to, scope, headline, sub
            case figures, chart, findings, breakdown, tokens, footnote, truncated
            case rangeDays = "range_days"
            case generatedAt = "generated_at"
            case headlineKind = "headline_kind"
            case tokensKeptSince = "tokens_kept_since"
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            available = c.value(.available, false)
            reason = c.value(.reason, "")
            range = c.value(.range, "30d")
            rangeDays = c.value(.rangeDays, 30)
            from = c.value(.from, "")
            to = c.value(.to, "")
            generatedAt = c.value(.generatedAt, 0)
            scope = c.value(.scope, "")
            headline = c.value(.headline, "")
            headlineKind = c.value(.headlineKind, "")
            sub = c.value(.sub, "")
            figures = c.value(.figures, [])
            chart = c.value(.chart, Chart())
            findings = c.value(.findings, [])
            breakdown = c.value(.breakdown, Breakdown())
            tokens = c.value(.tokens, Tokens())
            footnote = c.value(.footnote, "")
            tokensKeptSince = c.value(.tokensKeptSince, "")
            truncated = c.value(.truncated, false)
        }
    }

    struct Figure: Decodable, Equatable, Identifiable {
        var key = ""
        var tone = "green"
        var label = ""
        var valueText = ""
        var detail = ""
        var changeText = ""
        var spoken = ""
        var id: String { key }

        init() {}

        enum CodingKeys: String, CodingKey {
            case key, tone, label, detail, spoken
            case valueText = "value_text"
            case changeText = "change_text"
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            key = c.value(.key, "")
            tone = c.value(.tone, "green")
            label = c.value(.label, "")
            valueText = c.value(.valueText, "")
            detail = c.value(.detail, "")
            changeText = c.value(.changeText, "")
            spoken = c.value(.spoken, "")
        }
    }

    struct Chart: Decodable, Equatable {
        var caption = ""
        var source = ""
        var maxHours: Double = 1
        var ticks: [Double] = []
        var reviewText = ""
        var workText = ""
        var days: [ChartDay] = []
        var markers: [Marker] = []
        var spans: [Span] = []

        init() {}

        enum CodingKeys: String, CodingKey {
            case caption, source, ticks, days, markers, spans
            case maxHours = "max_hours"
            case endLabels = "end_labels"
        }

        enum EndKeys: String, CodingKey {
            case reviewText = "review_text"
            case workText = "work_text"
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            caption = c.value(.caption, "")
            source = c.value(.source, "")
            maxHours = c.value(.maxHours, 1)
            ticks = c.value(.ticks, [])
            days = c.value(.days, [])
            markers = c.value(.markers, [])
            spans = c.value(.spans, [])
            if let e = try? c.nestedContainer(keyedBy: EndKeys.self, forKey: .endLabels) {
                reviewText = e.value(.reviewText, "")
                workText = e.value(.workText, "")
            }
        }
    }

    struct ChartDay: Decodable, Equatable, Identifiable {
        var day = ""
        var label = ""
        var finished = 0
        var reviewHours: Double?
        var workHours: Double?
        var id: String { day }

        init() {}

        enum CodingKeys: String, CodingKey {
            case day, label, finished
            case reviewHours = "review_hours"
            case workHours = "work_hours"
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            day = c.value(.day, "")
            label = c.value(.label, "")
            finished = c.value(.finished, 0)
            reviewHours = c.maybe(.reviewHours)
            workHours = c.maybe(.workHours)
        }
    }

    struct Marker: Decodable, Equatable, Identifiable {
        var day = ""
        var label = ""
        var id: String { day + label }

        init() {}

        enum CodingKeys: String, CodingKey { case day, label }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            day = c.value(.day, "")
            label = c.value(.label, "")
        }
    }

    struct Span: Decodable, Equatable, Identifiable {
        var fromDay = ""
        var toDay = ""
        var label = ""
        var kind = ""
        var id: String { kind + fromDay }

        init() {}

        enum CodingKeys: String, CodingKey {
            case label, kind
            case fromDay = "from_day"
            case toDay = "to_day"
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            fromDay = c.value(.fromDay, "")
            toDay = c.value(.toDay, "")
            label = c.value(.label, "")
            kind = c.value(.kind, "")
        }
    }

    struct Finding: Decodable, Equatable, Identifiable {
        var kind = ""
        var tone = "amber"
        var title = ""
        var detail = ""
        var count = 0
        var fromDay = ""
        var toDay = ""
        var verb = ""
        var verbLabel = ""
        /// The Mac's loopback answer lists the cards a line is about; the
        /// phone's sealed answer never does, so this is empty there.
        var cards: [FindingCard] = []
        var id: String { kind + fromDay + title }

        init() {}

        enum CodingKeys: String, CodingKey {
            case kind, tone, title, detail, count, verb, cards
            case fromDay = "from_day"
            case toDay = "to_day"
            case verbLabel = "verb_label"
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            kind = c.value(.kind, "")
            tone = c.value(.tone, "amber")
            title = c.value(.title, "")
            detail = c.value(.detail, "")
            count = c.value(.count, 0)
            fromDay = c.value(.fromDay, "")
            toDay = c.value(.toDay, "")
            verb = c.value(.verb, "")
            verbLabel = c.value(.verbLabel, "")
            cards = c.value(.cards, [])
        }
    }

    struct FindingCard: Decodable, Equatable, Identifiable {
        var cardId = ""
        var title = ""
        var onBoard = false
        var id: String { cardId }

        init() {}

        enum CodingKeys: String, CodingKey {
            case title
            case cardId = "card_id"
            case onBoard = "on_board"
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            cardId = c.value(.cardId, "")
            title = c.value(.title, "")
            onBoard = c.value(.onBoard, false)
        }
    }

    struct Breakdown: Decodable, Equatable {
        var lead = ""
        var efficiencyPct = 0
        var segments: [Segment] = []

        init() {}

        enum CodingKeys: String, CodingKey {
            case lead, segments
            case efficiencyPct = "efficiency_pct"
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            lead = c.value(.lead, "")
            efficiencyPct = c.value(.efficiencyPct, 0)
            segments = c.value(.segments, [])
        }
    }

    struct Segment: Decodable, Equatable, Identifiable {
        var key = ""
        var label = ""
        var minutes: Double = 0
        var text = ""
        var id: String { key }

        init() {}

        enum CodingKeys: String, CodingKey { case key, label, minutes, text }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            key = c.value(.key, "")
            label = c.value(.label, "")
            minutes = c.value(.minutes, 0)
            text = c.value(.text, "")
        }
    }

    struct Tokens: Decodable, Equatable {
        var lead = ""
        var days: [TokenDay] = []

        init() {}

        enum CodingKeys: String, CodingKey { case lead, days }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            lead = c.value(.lead, "")
            days = c.value(.days, [])
        }
    }

    struct TokenDay: Decodable, Equatable, Identifiable {
        var day = ""
        var label = ""
        var tokensK: Double = 0
        var text = ""
        var id: String { day }

        init() {}

        enum CodingKeys: String, CodingKey {
            case day, label, text
            case tokensK = "tokens_k"
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            day = c.value(.day, "")
            label = c.value(.label, "")
            tokensK = c.value(.tokensK, 0)
            text = c.value(.text, "")
        }
    }

    /// The ranges the page offers, in the order the switch draws them.
    static let ranges = ["7d", "30d", "90d"]

    /// The switch's words for a range key.
    static func rangeLabel(_ key: String) -> String {
        switch key {
        case "7d": return "7 days"
        case "90d": return "90 days"
        default: return "30 days"
        }
    }

    /// A range the page knows; a held `today` or `all` from the old page, or
    /// anything else, reads as 30 days.
    static func normalizedRange(_ key: String) -> String {
        ranges.contains(key) ? key : "30d"
    }

    /// One point on a chart, in the chart's own coordinates (y grows down).
    struct Pt: Equatable {
        var x: Double
        var y: Double
    }

    /// The chart's pure geometry. A day without a value (fewer than three
    /// finished cards) breaks the line: each run of consecutive values is its
    /// own polyline, never joined across the gap.
    enum Layout {
        static func points(days: [Double?], width: Double, height: Double,
                           maxHours: Double) -> [[Pt]] {
            let top = maxHours > 0 ? maxHours : 1
            let step = days.count > 1 ? width / Double(days.count - 1) : 0
            var runs: [[Pt]] = []
            var run: [Pt] = []
            for (i, value) in days.enumerated() {
                guard let value = value else {
                    if !run.isEmpty { runs.append(run); run = [] }
                    continue
                }
                let y = height - min(max(value, 0), top) / top * height
                run.append(Pt(x: Double(i) * step, y: y))
            }
            if !run.isEmpty { runs.append(run) }
            return runs
        }

        /// Every how-many-th day carries a date label so the labels never touch.
        static func xLabelStride(width: Double, count: Int) -> Int {
            if count <= 1 || width <= 0 { return 1 }
            return max(1, Int((Double(count) * 56 / width).rounded(.up)))
        }

        /// A segment of the time bar writes its time inside only when wide enough.
        static func segmentShowsText(share: Double) -> Bool {
            share >= 0.12
        }

        /// A bar's height for `value` against the tallest `max`.
        static func barHeight(value: Double, max: Double, height: Double) -> Double {
            guard max > 0, value > 0 else { return 0 }
            return min(value, max) / max * height
        }
    }
}
