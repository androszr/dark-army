import Foundation

/// How the dashboard's limits panel and the top bar fold the rate-limit
/// windows: one **dial per account** (`UsageDialRow` draws what these say) and
/// one small **ring per window** (`LookRings`). Foundation only,
/// and pure, so the tests can pin it.
///
/// A dial has up to two rings: the **outer** is the account's short window
/// (Claude's five hours, Codex's primary), the **inner** its long window
/// (seven days). A provider with one window only (Grok's week) is drawn as one
/// thick ring, so its long window takes the outer slot and there is no inner.
/// Every other window an account reports — the per-model week (Fable) above
/// all — is **minor**: a row in the dial's details and a word in its spoken label,
/// never a ring and never on the tile.
///
/// The runs come from `UsageAccountRules`: one per provider, and within
/// Claude one per account, in the band's order. A provider that has sent no
/// window gets no dial — Codex and Grok appear the first time Dark Army reads
/// one of theirs, which is what "only if they are installed" means here.
enum UsageDialRules {
    /// Which slot a window fills on its account's dial.
    enum Slot: Equatable { case short, long, minor }

    /// One account's dial.
    struct Dial: Identifiable {
        /// The run key (`UsageAccountRules.runKey`): stable across polls.
        let id: String
        let provider: String
        /// "Main", "Work", "Codex", "Grok".
        let name: String
        /// The ring drawn outside: the short window, or the long one when the
        /// account has no short window.
        var outer: UsageBar?
        /// The ring drawn inside: the long window, only when there is a short
        /// one outside it.
        var inner: UsageBar?
        /// Every other window, in the daemon's order.
        var minor: [UsageBar] = []

        /// The windows drawn as rings, outer first.
        var rings: [UsageBar] { [outer, inner].compactMap { $0 } }
    }

    static let fiveHours: Double = 5 * 3600
    static let sevenDays: Double = 7 * 86400

    /// The slot a window takes. Claude's `session` and `weekly_all`, Grok's
    /// `grok_weekly`, and a Codex window by the length its label names
    /// ("5h", "7d" — `codex_rollouts.py`). Anything this panel has not been
    /// taught is minor: shown in words, never guessed into a ring.
    static func slot(_ bar: UsageBar) -> Slot {
        switch bar.kind {
        case "session": return .short
        case "weekly_all", "grok_weekly": return .long
        case "weekly_scoped": return .minor
        default:
            if bar.kind.hasPrefix("codex_") {
                if bar.shortLabel.hasSuffix("h") { return .short }
                if bar.shortLabel.hasSuffix("d") { return .long }
            }
            return .minor
        }
    }

    /// How long a window runs, for the time tick and the pace. nil for a
    /// window whose length cannot be read: it is drawn without either.
    static func length(_ bar: UsageBar) -> Double? {
        if bar.kind.hasPrefix("codex_") {
            let label = bar.shortLabel
            if let n = Double(label.dropLast()), n > 0 {
                if label.hasSuffix("h") { return n * 3600 }
                if label.hasSuffix("d") { return n * 86400 }
            }
            return nil
        }
        switch bar.kind {
        case "session": return fiveHours
        case "weekly_all", "grok_weekly", "weekly_scoped": return sevenDays
        default: return nil
        }
    }

    /// The window's short tag: "5h", "7d", or the model's name for a
    /// per-model week ("Fable").
    static func tag(_ bar: UsageBar) -> String {
        if bar.kind == "weekly_scoped" {
            return UsageChipText.modelSuffix(title: bar.title)
        }
        return UsageChipText.label(kind: bar.kind, shortLabel: bar.shortLabel,
                                   title: bar.title)
    }

    /// The window's name in the details: "5 hours", "7 days", "Fable week".
    static func longName(_ bar: UsageBar) -> String {
        if bar.kind == "weekly_scoped" { return "\(tag(bar)) week" }
        guard let seconds = length(bar) else { return bar.title }
        if seconds < 86400 {
            let h = Int(seconds / 3600)
            return h == 1 ? "1 hour" : "\(h) hours"
        }
        let d = Int(seconds / 86400)
        return d == 1 ? "1 day" : "\(d) days"
    }

    /// The account's name on its dial.
    static func name(_ bar: UsageBar) -> String {
        if UsageAccountRules.isClaude(bar) { return UsageAccountRules.accountName(bar) }
        switch bar.provider {
        case "codex": return "Codex"
        case "grok": return "Grok"
        default: return bar.provider.prefix(1).uppercased() + bar.provider.dropFirst()
        }
    }

    /// The figure a window can be trusted to show: its percentage, unless the
    /// window has already reset (`stale`) or sent none.
    static func live(_ bar: UsageBar) -> Double? {
        guard !bar.stale, let pct = bar.percent else { return nil }
        return min(max(pct, 0), 100)
    }

    /// The bars folded into dials, one per run, in the order the runs arrive.
    static func dials(_ bars: [UsageBar]) -> [Dial] {
        var order: [String] = []
        var grouped: [String: [UsageBar]] = [:]
        for bar in UsageAccountRules.ordered(bars) {
            let key = UsageAccountRules.runKey(bar)
            if grouped[key] == nil { order.append(key) }
            grouped[key, default: []].append(bar)
        }
        return order.compactMap { key in
            guard let run = grouped[key], let first = run.first else { return nil }
            var short: UsageBar?
            var long: UsageBar?
            var minor: [UsageBar] = []
            for bar in run {
                switch slot(bar) {
                case .short where short == nil: short = bar
                case .long where long == nil: long = bar
                default: minor.append(bar)
                }
            }
            var dial = Dial(id: key, provider: first.provider.isEmpty ? "claude" : first.provider,
                            name: name(first))
            if let short {
                dial.outer = short
                dial.inner = long
            } else {
                dial.outer = long
            }
            dial.minor = minor
            // A run of nothing but minor windows still gets a dial: its first
            // window becomes the ring rather than the account vanishing.
            if dial.outer == nil, !minor.isEmpty {
                dial.outer = minor.removeFirst()
                dial.minor = minor
            }
            return dial
        }
    }

    /// The ring whose figure goes in the centre: the fuller of the two that
    /// carry a live figure. nil when neither does — the centre says so.
    static func centre(_ dial: Dial) -> UsageBar? {
        dial.rings.filter { live($0) != nil }
            .max { (live($0) ?? 0) < (live($1) ?? 0) }
    }

    /// The one line under the dial's name: the ring that is not in the
    /// centre ("7d 14%"), or, for a one-ring dial, when it resets — with no
    /// time of day unless that is today, so the line fits the tile.
    static func subline(_ dial: Dial, now: Date = Date(),
                        calendar: Calendar = .current) -> String {
        let middle = centre(dial)
        if let other = dial.rings.first(where: { $0.id != middle?.id }) {
            return "\(tag(other)) \(UsageChipText.figure(percent: other.percent, stale: other.stale))"
        }
        if let at = dial.outer?.resetsAt, dial.outer?.stale == false {
            return shortReset(at: Date(timeIntervalSince1970: at), now: now, calendar: calendar)
        }
        return ""
    }

    /// "resets 19:20" for today, "resets 22 Dec" for any other day. The words
    /// are English, so the date is too (`en_US_POSIX`). The full time is in the
    /// details (`UsageResetText.label`).
    static func shortReset(at date: Date, now: Date = Date(),
                           calendar: Calendar = .current) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.calendar = calendar
        formatter.timeZone = calendar.timeZone
        formatter.dateFormat = calendar.isDate(date, inSameDayAs: now) ? "HH:mm" : "d MMM"
        return "resets " + formatter.string(from: date)
    }

    // MARK: - staying open

    /// How many looks in a row must find the pointer away before the details close.
    static let awayLooks = 2

    /// Whether details that are not pinned stay open: the pointer is on the
    /// dial, on the details, or within a few points of either.
    static func keepsOpen(pointer: CGPoint, dial: CGRect?, details: CGRect?) -> Bool {
        [dial, details].compactMap { $0?.insetBy(dx: -4, dy: -4) }.contains { $0.contains(pointer) }
    }

    // MARK: - the top bar's rings

    /// Where a usage dial or ring is drawn, for the analytics event.
    enum Place: String { case dashboard, topBar = "top_bar" }

    /// One window drawn as its own small ring, with the account it belongs to.
    struct WindowRing: Identifiable {
        let dial: Dial
        let bar: UsageBar
        var id: String { bar.id }
    }

    /// Every dial's rings, outer then inner, in dial order.
    static func windowRings(_ dials: [Dial]) -> [WindowRing] {
        dials.flatMap { dial in dial.rings.map { WindowRing(dial: dial, bar: $0) } }
    }

    /// How many rings the top bar keeps when it cannot show them all.
    static let topBarRoom = [4, 2, 1]

    /// The `room` fullest windows (a window with no live figure ranks last,
    /// ties keep their order), drawn in their original order, and how many
    /// were left out.
    static func busiest(_ rings: [WindowRing], room: Int) -> (shown: [WindowRing], more: Int) {
        let keep = max(room, 0)
        let ranked = rings.enumerated().sorted { a, b in
            let x = live(a.element.bar), y = live(b.element.bar)
            switch (x, y) {
            case let (x?, y?): return x != y ? x > y : a.offset < b.offset
            case (.some, .none): return true
            case (.none, .some): return false
            case (.none, .none): return a.offset < b.offset
            }
        }
        let chosen = Set(ranked.prefix(keep).map(\.offset))
        let shown = rings.enumerated().filter { chosen.contains($0.offset) }.map(\.element)
        return (shown, max(rings.count - keep, 0))
    }

    /// What the top bar tries, widest first: everything, the busiest four, the
    /// busiest two, the busiest one (one ring stays), then "+n" alone.
    static func topBarCandidates(_ rings: [WindowRing]) -> [(shown: [WindowRing], more: Int)] {
        [(rings, 0)]
            + topBarRoom.filter { $0 < rings.count }.map { busiest(rings, room: $0) }
            + [([], rings.count)]
    }

    /// The strip's tiers: calm under 75%, tight to 90%, critical from 90%.
    enum Tier: String { case calm, tight, critical, unknown }

    static func tier(_ percent: Double?) -> Tier {
        guard let percent else { return .unknown }
        return percent >= 90 ? .critical : percent >= 75 ? .tight : .calm
    }

    /// The worst tier on the dial's rings, for the analytics event.
    static func worst(_ dial: Dial) -> Tier {
        let tiers = dial.rings.map { tier(live($0)) }
        if tiers.contains(.critical) { return .critical }
        if tiers.contains(.tight) { return .tight }
        if tiers.contains(.calm) { return .calm }
        return .unknown
    }

    /// How far through its window the clock is, 0…1. nil without a reset
    /// time or a known length, or once the window has reset.
    static func elapsed(_ bar: UsageBar, now: Date = Date()) -> Double? {
        guard !bar.stale, let at = bar.resetsAt, let length = length(bar) else { return nil }
        let left = at - now.timeIntervalSince1970
        guard left >= 0 else { return nil }
        return min(max(1 - left / length, 0), 1)
    }

    /// "in 3 h 50 min", "in 1 d 19 h", "in 12 min".
    static func countdown(to at: Double, now: Date = Date()) -> String {
        let left = Int(at - now.timeIntervalSince1970)
        guard left > 0 else { return "now" }
        let days = left / 86400, hours = (left % 86400) / 3600, minutes = (left % 3600) / 60
        if days > 0 { return hours > 0 ? "in \(days) d \(hours) h" : "in \(days) d" }
        if hours > 0 { return minutes > 0 ? "in \(hours) h \(minutes) min" : "in \(hours) h" }
        return "in \(max(minutes, 1)) min"
    }

    /// How the window is being spent against the clock.
    enum Pace: Equatable {
        /// Under 15% of the window gone: one burst reads as a crisis.
        case early
        /// Using it faster than time passes; `fullAt` when, at this rate, it
        /// runs out before the window resets.
        case ahead(fullAt: Date?)
        case onPace
        case behind
    }

    static func pace(_ bar: UsageBar, now: Date = Date()) -> Pace? {
        guard let used = live(bar), let e = elapsed(bar, now: now),
              let length = length(bar), let at = bar.resetsAt else { return nil }
        if e < 0.15 { return .early }
        let u = used / 100
        if u > e + 0.05 {
            let spent = e * length
            guard u > 0, spent > 0 else { return .ahead(fullAt: nil) }
            let toFull = (1 - u) * spent / u
            let full = now.addingTimeInterval(toFull)
            return .ahead(fullAt: full.timeIntervalSince1970 < at ? full : nil)
        }
        if u < e - 0.05 { return .behind }
        return .onPace
    }

    /// The pace in words, for the details.
    static func paceWords(_ pace: Pace?, now: Date = Date()) -> String {
        switch pace {
        case .none: return ""
        case .early?: return "too early to call"
        case .onPace?: return "on pace"
        case .behind?: return "behind pace, room to spare"
        case .ahead(let full)?:
            guard let full else { return "ahead of pace" }
            let words = UsageResetText.label(at: full, now: now)
                .replacingOccurrences(of: "resets ", with: "")
            return "ahead of pace · full around \(words)"
        }
    }

    /// Where a figure came from, in words; empty where the daemon names no
    /// source.
    static func sourceWords(_ source: String) -> String {
        switch source {
        case "statusline": return "Claude Code's status line"
        case "cache": return "Claude Code's usage cache"
        case "oauth": return "the live usage fetch"
        default: return ""
        }
    }
}
