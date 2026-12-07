import Foundation

/// How the usage chips tell two Claude accounts apart
/// (`docs/transport-contract.md`, *Usage bars name their account, never its
/// email*). Foundation only, and pure: `UsageRow` draws what these say.
///
/// The daemon sends Main's Claude bars first and every other account's last,
/// after Codex and Grok, so a reader that takes the first match keeps finding
/// Main's. The row wants each account's run beside Main's instead, so
/// `ordered` moves them there. With one Claude account every rule here is the
/// identity: the bars, the runs, the names and the hover are what they were.
enum UsageAccountRules {
    /// A Claude bar: the provider names Claude, or names nobody.
    static func isClaude(_ bar: UsageBar) -> Bool {
        bar.provider.isEmpty || bar.provider == "claude"
    }

    /// A bar of Main's — no account named (a single account, an older
    /// daemon), or Main's own id.
    static func isMain(_ bar: UsageBar) -> Bool {
        bar.account.isEmpty || bar.account == "main"
    }

    /// The account a bar belongs to, `"main"` for Main.
    static func accountKey(_ bar: UsageBar) -> String {
        isMain(bar) ? "main" : bar.account
    }

    /// Which run a chip belongs to: one per provider, and within Claude one
    /// per account. A rule and the run's mark open each.
    static func runKey(_ bar: UsageBar) -> String {
        isClaude(bar) ? "claude:\(accountKey(bar))" : bar.provider
    }

    /// The bars with every other Claude account's moved to sit right after
    /// Main's last Claude bar, each run in the daemon's order. Stable; with
    /// no other account the list comes back unchanged.
    static func ordered(_ bars: [UsageBar]) -> [UsageBar] {
        let others = bars.filter { isClaude($0) && !isMain($0) }
        guard !others.isEmpty else { return bars }
        var rest = bars.filter { !(isClaude($0) && !isMain($0)) }
        guard let last = rest.lastIndex(where: { isClaude($0) }) else {
            return others + rest
        }
        rest.insert(contentsOf: others, at: last + 1)
        return rest
    }

    /// More than one Claude account among the bars.
    static func hasSeveralClaudeAccounts(_ bars: [UsageBar]) -> Bool {
        Set(bars.filter(isClaude).map(accountKey)).count > 1
    }

    /// The account's name for a chip: its label, else "Main" for Main, else
    /// its id.
    static func accountName(_ bar: UsageBar) -> String {
        if !bar.accountLabel.isEmpty { return bar.accountLabel }
        return isMain(bar) ? "Main" : bar.account
    }

    /// The name line of a chip that opens a run: "Work · 5h" when more than
    /// one Claude account is present, and always for an account that is not
    /// Main's — alone it would otherwise read as Main's. Else the window's
    /// own short name.
    static func chipLabel(bar: UsageBar, base: String, several: Bool) -> String {
        guard isClaude(bar), several || !isMain(bar) else { return base }
        return "\(accountName(bar)) · \(base)"
    }

    /// Whether a chip's hover names its account: with several Claude
    /// accounts, and always for an account that is not Main's.
    static func namesAccount(_ bar: UsageBar, several: Bool) -> Bool {
        isClaude(bar) && (several || !isMain(bar))
    }

    /// The hover's last line: the account's email where the menu bar read
    /// one, else its name, else nothing.
    static func hoverLine(label: String, email: String) -> String {
        if !email.isEmpty { return "Account: \(email)" }
        if !label.isEmpty { return "Account: \(label)" }
        return ""
    }
}
