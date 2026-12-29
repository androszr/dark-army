import Foundation

/// Which usage bar is the 7d / 5h figure for an offered assistant.
///
/// Foundation only: the host-suite pin slices this enum and runs it under
/// `swiftc` against a fixture report. A stale bar is no reading — the same
/// doctrine as `menu_format.limit_percent` and the Usage tab's window row.
enum ComposerUsageRule {
    struct Figure: Equatable {
        let window: String      // "7d" or "5h"
        let percent: Double?    // nil where the phone holds no reading
        let stale: Bool
    }
    struct Row: Equatable {
        let provider: String
        let figures: [Figure]   // 7d first, then 5h where offered
    }

    /// A bar of Main's Claude account: one naming no account (a Mac with one
    /// account, or an older one) or Main's own id. The top bar's ring and the
    /// composer row read Main's figures alone, even where Main has no reading
    /// and another account's bar would otherwise win. The widget follows the
    /// account in use instead (`WidgetUsageRule`).
    static func isMainAccount(_ bar: UsageBar) -> Bool {
        bar.account.isEmpty || bar.account == "main"
    }

    /// The provider's seven-day bar, or nil. Claude: kind "weekly_all"
    /// (never "weekly_scoped"), Main's account only. Grok: kind
    /// "grok_weekly". Codex (kind prefixed "codex_"): the bar whose group is
    /// "weekly"; against a bar carrying no group, the one whose label ends
    /// in "d". Anyone else: group "weekly". First match in the daemon's order.
    static func sevenDay(for provider: String, in bars: [UsageBar]) -> UsageBar? {
        if provider == "claude" {
            return bars.first {
                $0.provider == provider && $0.kind == "weekly_all" && isMainAccount($0)
            }
        }
        if provider == "grok" {
            return bars.first { $0.provider == provider && $0.kind == "grok_weekly" }
        }
        if provider == "codex" {
            if let weekly = bars.first(where: {
                $0.provider == provider && $0.kind.hasPrefix("codex_") && $0.group == "weekly"
            }) {
                return weekly
            }
            return bars.first {
                $0.provider == provider
                    && $0.kind.hasPrefix("codex_")
                    && $0.group.isEmpty
                    && $0.shortLabel.hasSuffix("d")
            }
        }
        return bars.first { $0.provider == provider && $0.group == "weekly" }
    }

    /// Claude's five-hour bar (kind "session"), Main's account only; nil for
    /// every other provider.
    static func fiveHour(for provider: String, in bars: [UsageBar]) -> UsageBar? {
        guard provider == "claude" else { return nil }
        return bars.first {
            $0.provider == provider && $0.kind == "session" && isMainAccount($0)
        }
    }

    /// One row per offered tool in the daemon's order — the switch's
    /// tile order — each with its 7d figure and, for Claude, its 5h.
    /// A provider with no matching bar gets a Figure with percent nil.
    static func rows(tools: [String], bars: [UsageBar]) -> [Row] {
        tools.map { provider in
            var figures = [figure(window: "7d", bar: sevenDay(for: provider, in: bars))]
            if provider == "claude" {
                figures.append(figure(window: "5h", bar: fiveHour(for: provider, in: bars)))
            }
            return Row(provider: provider, figures: figures)
        }
    }

    /// "Claude, 7 day 42 percent, 5 hour 18 percent" /
    /// "Grok, 7 day no reading". Stale reads as "no reading".
    static func spoken(row: Row, name: String) -> String {
        var parts = [name]
        for item in row.figures {
            let window: String
            switch item.window {
            case "7d": window = "7 day"
            case "5h": window = "5 hour"
            default: window = item.window
            }
            if let percent = item.percent, !item.stale {
                parts.append("\(window) \(Int(percent)) percent")
            } else {
                parts.append("\(window) no reading")
            }
        }
        return parts.joined(separator: ", ")
    }

    /// A missing bar and a stale bar are both no reading; `stale` stays
    /// so the view can say which of the two it is.
    static func figure(window: String, bar: UsageBar?) -> Figure {
        guard let bar else {
            return Figure(window: window, percent: nil, stale: false)
        }
        if bar.stale {
            return Figure(window: window, percent: nil, stale: true)
        }
        return Figure(window: window, percent: bar.percent, stale: false)
    }
}

/// The one limit a widget shows: that of the Claude account most agents run
/// on, among those freshly read. Foundation only, like the rule above.
enum WidgetUsageRule {
    struct Account: Equatable {
        var id: String
        var label: String
        var sessions: Int
        var next: Bool
        var main: Bool
    }

    struct Pick: Equatable {
        var provider: String
        /// The bar the figure came from, for its short label.
        var bar: UsageBar?
        /// Whole, so a fraction earns no reload.
        var percent: Double
        var stale: Bool
        var name: String
        var window: String
    }

    /// One entry per provider, the headline first.
    static func picks(bars: [UsageBar], accounts: [Account]) -> [Pick] {
        var order: [String] = []
        var headline: [String: UsageBar] = [:]
        for bar in bars where bar.provider != "claude" && headline[bar.provider] == nil {
            headline[bar.provider] = bar
            order.append(bar.provider)
        }
        let others = order.compactMap { headline[$0] }.map { pick($0, name: name($0.provider)) }
        if let claude = claude(bars: bars, accounts: accounts) { return [claude] + others }
        // No Claude at all: the first provider with a fresh figure leads.
        return others.filter { !$0.stale } + others.filter { $0.stale }
    }

    private static func claude(bars: [UsageBar], accounts: [Account]) -> Pick? {
        let claude = bars.filter { $0.provider == "claude" }
        var listed = accounts
        for bar in claude {
            let id = owner(bar)
            if !listed.contains(where: { $0.id == id }) {
                listed.append(Account(id: id, label: bar.accountLabel, sessions: 0,
                                      next: false, main: id == "main"))
            }
        }
        // The Mac lists Main for everyone: with no Claude figure, no other
        // account and no session on it, there is no Claude account here.
        guard !claude.isEmpty || listed.contains(where: { !$0.main || $0.sessions > 0 })
        else { return nil }
        let windows = claude.filter { $0.kind == "session" || $0.kind == "weekly_all" }
        func fresh(_ id: String, _ kind: String) -> UsageBar? {
            windows.first { owner($0) == id && $0.kind == kind && !$0.stale && $0.percent != nil }
        }
        // Most sessions, then the one marked next, then Main, then wire order.
        let ranked = listed.enumerated().sorted { a, b in
            let x = a.element, y = b.element
            if x.sessions != y.sessions { return x.sessions > y.sessions }
            if x.next != y.next { return x.next }
            if x.main != y.main { return x.main }
            return a.offset < b.offset
        }.map(\.element)
        func named(_ account: Account) -> String {
            guard listed.count > 1 else { return "Claude" }
            if !account.label.isEmpty { return account.label }
            return account.main ? "Main" : "Claude"
        }
        for account in ranked {
            // Five hours, else that account's week.
            if let bar = fresh(account.id, "session") ?? fresh(account.id, "weekly_all") {
                return pick(bar, name: named(account))
            }
        }
        // Nothing fresh: a stale entry, so the widget says it was not read.
        return Pick(provider: "claude", bar: windows.first, percent: 0, stale: true,
                    name: named(ranked[0]), window: "5 hours")
    }

    private static func owner(_ bar: UsageBar) -> String {
        bar.account.isEmpty ? "main" : bar.account
    }

    private static func pick(_ bar: UsageBar, name: String) -> Pick {
        let week = bar.kind.hasSuffix("weekly") || bar.kind == "weekly_all"
            || bar.group == "weekly" || bar.shortLabel.hasSuffix("d")
        let stale = bar.stale || bar.percent == nil
        return Pick(provider: bar.provider, bar: bar,
                    percent: stale ? 0 : (bar.percent ?? 0).rounded(), stale: stale,
                    name: name, window: week ? "the week" : "5 hours")
    }

    private static func name(_ provider: String) -> String {
        provider.capitalized
    }
}
