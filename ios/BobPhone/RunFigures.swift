import Foundation

/// What a card has cost so far and how long its assistant has actually
/// worked — the phone's copy of the panel's one wording rule.
///
/// **Byte-pinned with `panel/Sources/BobPanel/RunFigures.swift` from the
/// `enum RunFigures {` line down** (`host/tests/test_run_figures.py`), the
/// `Markdown` / `Specialists` discipline: edit both copies together. Only
/// this header may differ. Foundation only, so the phone can carry it
/// unchanged.
///
/// The daemon composes the figures (`run_figures.py`) at minute, cent and
/// whole-percent granularity and buys the frame that draws a moved one;
/// neither client ages anything — the line is drawn as it arrived, and no
/// clock on either surface depends on the frame's own stamp.
enum RunFigures {
    /// The wire object, decoded tolerantly: every member through `value` /
    /// `maybe`, so `{}` and `{"cost_usd": null}` decode without throwing.
    /// `costUsd`, `activeSeconds` and `ctxPercent` are **optionals, not
    /// zeros** — a cost Dark Army could not measure is said in words, never as
    /// `$0`, and a card with no execution span at all (refined, never
    /// started) carries no time part rather than "under a minute".
    struct Figures: Decodable, Equatable {
        var costUsd: Double?
        var costCoverage = "unknown"
        var activeSeconds: Int?
        var activeTicking = false
        var ctxPercent: Int?
        var attempts = 0

        enum CodingKeys: String, CodingKey {
            case attempts
            case costUsd = "cost_usd"
            case costCoverage = "cost_coverage"
            case activeSeconds = "active_seconds"
            case activeTicking = "active_ticking"
            case ctxPercent = "ctx_percent"
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            costUsd = c.maybe(.costUsd)
            costCoverage = c.value(.costCoverage, "unknown")
            activeSeconds = c.maybe(.activeSeconds)
            activeTicking = c.value(.activeTicking, false)
            ctxPercent = c.maybe(.ctxPercent)
            attempts = c.value(.attempts, 0)
        }

        init(costUsd: Double? = nil, costCoverage: String = "unknown",
             activeSeconds: Int? = nil, activeTicking: Bool = false,
             ctxPercent: Int? = nil, attempts: Int = 0) {
            self.costUsd = costUsd
            self.costCoverage = costCoverage
            self.activeSeconds = activeSeconds
            self.activeTicking = activeTicking
            self.ctxPercent = ctxPercent
            self.attempts = attempts
        }
    }

    /// The daemon's own words for a cost it could not measure
    /// (`run_figures.COST_UNKNOWN`).
    static let costUnknown = "cost unknown"

    static let separator = " · "

    /// The one line: `"$1.40 · 23 min · 61% ctx"`, `"$1.40 (partial) · 23
    /// min"`, `"cost unknown · 23 min · 2 attempts"`, `"$0.31"` for a card
    /// refined but never started. **nil in, nil out** — a card with no
    /// figures draws no line, not a dash.
    static func line(_ f: Figures?) -> String? {
        guard let f else { return nil }
        var parts: [String] = []
        if let usd = f.costUsd, f.costCoverage != "unknown" {
            parts.append(money(usd) + (f.costCoverage == "partial" ? " (partial)" : ""))
        } else {
            parts.append(costUnknown)
        }
        if let seconds = f.activeSeconds {
            parts.append(duration(seconds))
        }
        if let pct = f.ctxPercent {
            parts.append("\(pct)% ctx")
        }
        if f.attempts > 1 {
            parts.append("\(f.attempts) attempts")
        }
        return parts.joined(separator: separator)
    }

    /// `AgentDetailPane.money`'s rule, restated here so the phone can share
    /// it: two decimals under ten dollars, one above.
    static func money(_ usd: Double) -> String {
        usd < 10 ? String(format: "$%.2f", usd) : String(format: "$%.1f", usd)
    }

    /// Minutes, because the daemon publishes minutes: under one is said in
    /// words, an hour and up is `h` and `min`.
    static func duration(_ seconds: Int) -> String {
        let total = max(seconds, 0)
        if total < 60 { return "under a minute" }
        let minutes = total / 60
        if total < 3600 { return "\(minutes) min" }
        return "\(minutes / 60) h \(minutes % 60) min"
    }
}

/// How far along a running card probably is, judged against earlier,
/// similar finished cards — the ring beside a working session.
///
/// The daemon makes the judgement (`run_estimate.py`): it weighs every
/// finished card by how alike it is (same project, area, kind, crew size,
/// plan length) and publishes `run_estimate` only for an In-progress card
/// with a live run and at least three usable earlier runs. Both clients
/// draw it as it arrived and never age it. It is an estimate, and every
/// word below says so: the fill never reaches the full ring while the run
/// is still going, and a run past its usual length says so rather than
/// pretending to be nearly done.
enum RunEstimate {
    struct Estimate: Decodable, Equatable {
        var progress = 0.0
        var expectedSeconds = 0
        var remainingSeconds = 0
        var over = false
        var basis = 0
        var similar = 0

        enum CodingKeys: String, CodingKey {
            case progress, over, basis, similar
            case expectedSeconds = "expected_seconds"
            case remainingSeconds = "remaining_seconds"
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            progress = c.value(.progress, 0.0)
            expectedSeconds = c.value(.expectedSeconds, 0)
            remainingSeconds = c.value(.remainingSeconds, 0)
            over = c.value(.over, false)
            basis = c.value(.basis, 0)
            similar = c.value(.similar, 0)
        }

        init(progress: Double = 0, expectedSeconds: Int = 0,
             remainingSeconds: Int = 0, over: Bool = false,
             basis: Int = 0, similar: Int = 0) {
            self.progress = progress
            self.expectedSeconds = expectedSeconds
            self.remainingSeconds = remainingSeconds
            self.over = over
            self.basis = basis
            self.similar = similar
        }
    }

    /// The ring's fill, clamped to 0...1 whatever arrived.
    static func fraction(_ e: Estimate) -> Double {
        guard e.progress.isFinite else { return 0 }
        return min(max(e.progress, 0), 1)
    }

    /// The figure inside or beside the ring: `~42%`.
    static func percent(_ e: Estimate) -> String {
        "~\(Int((fraction(e) * 100).rounded(.down)))%"
    }

    /// The one line: `"~42% · ~12 min left · from 9 past runs"`, `"~80% ·
    /// about done · from 9 past runs"`, `"longer than usual (~25 min) · from 9
    /// past runs"`. **nil in, nil out** — no estimate draws nothing.
    static func line(_ e: Estimate?) -> String? {
        guard let e else { return nil }
        var parts: [String] = []
        if e.over {
            parts.append("longer than usual (~\(RunFigures.duration(e.expectedSeconds)))")
        } else {
            parts.append(percent(e))
            parts.append(e.remainingSeconds >= 60
                ? "~\(RunFigures.duration(e.remainingSeconds)) left"
                : "about done")
        }
        parts.append(basisWords(e))
        return parts.joined(separator: RunFigures.separator)
    }

    /// The time-left words alone: `~6 min left`, `about done`, `longer
    /// than usual` — what a running Review & merge adds to its words.
    static func timeLeft(_ e: Estimate) -> String {
        if e.over { return "longer than usual" }
        return e.remainingSeconds >= 60
            ? "~\(RunFigures.duration(e.remainingSeconds)) left"
            : "about done"
    }

    /// Where the guess came from, so it is never read as a measurement.
    static func basisWords(_ e: Estimate) -> String {
        e.basis == 1 ? "from 1 past run" : "from \(e.basis) past runs"
    }

    /// The line said out loud, with "estimated" in front.
    static func spoken(_ e: Estimate?) -> String {
        guard let text = line(e) else { return "" }
        return "estimated " + text.replacingOccurrences(of: "~", with: "about ")
            .replacingOccurrences(of: RunFigures.separator, with: ", ")
    }
}
