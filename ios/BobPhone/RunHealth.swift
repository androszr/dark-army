import Foundation

/// The run-health line (`RunHealthLine`) and the change-risk word
/// (`ChangeRiskLabel`, below), drawn verbatim wherever a card with a run is shown:
/// the card tile, the card window's status section and the phone's card
/// screen. The daemon decides every figure (`run_health.py`); this file only
/// spells them, so both clients read the same words from the same object.
///
/// **Byte-copied to `ios/BobPhone/RunHealth.swift`** and pinned equal by
/// `host/tests/test_run_health.py`. Foundation only, no view, no clock.
///
/// The word comes first — TYPICAL, LARGE, WORRYING, or UNSIZED where the
/// daemon could not size the run — so the line can be understood without
/// colour; `attention` is a second signal, never the only one.
enum RunHealthLine {
    /// `LARGE · 84t · 2.1M · ctx 65% · asks 3 · refusals 1 · attempt 2 ·
    /// back 1 · fixes 2 · failed 30, mostly failing commands · effort high`. Unknown figures are left out rather
    /// than drawn as zero; an absent fix count draws `fixes –`, because a run
    /// nobody counted is not a run with no fix rounds. The failure
    /// figure is absent for nil and for 0 (never `failed 0`). The effort is the one
    /// the session itself reported, last, and absent while unknown.
    static func text(_ h: RunHealth) -> String {
        var parts: [String] = []
        parts.append(sizeWord(h.sizeClass))
        if let turns = h.turns { parts.append("\(turns)t") }
        if let k = h.tokensK { parts.append(tokens(k)) }
        if let pct = h.ctxPct { parts.append("ctx \(pct)%") }
        parts.append("asks \(h.asks)")
        parts.append("refusals \(h.refusals)")
        parts.append("attempt \(h.attempts)")
        if h.returns > 0 { parts.append("back \(h.returns)") }
        if let fixes = h.fixRounds {
            parts.append("fixes \(fixes)")
        } else {
            parts.append("fixes –")
        }
        if let n = h.failedCalls, n > 0 {
            parts.append(failureWord(h.failedKind).map { "failed \(n), mostly \($0)" }
                         ?? "failed \(n)")
        }
        if !h.effort.isEmpty { parts.append("effort \(h.effort)") }
        return parts.joined(separator: " · ")
    }

    /// The Map tile's short chip: the size word, then only the counters worth
    /// a second look (`LARGE · asks 3 · attempt 2`). Every fact is the
    /// daemon's; no word is added here.
    static func chip(_ h: RunHealth) -> String {
        var parts: [String] = [sizeWord(h.sizeClass)]
        if h.asks > 0 { parts.append("asks \(h.asks)") }
        if h.attempts > 1 { parts.append("attempt \(h.attempts)") }
        if h.returns > 0 { parts.append("back \(h.returns)") }
        return parts.joined(separator: " · ")
    }

    /// The same facts as one sentence, for VoiceOver, with the basis the
    /// daemon judged the size against.
    static func spoken(_ h: RunHealth) -> String {
        var parts: [String] = []
        parts.append(sizeSentence(h.sizeClass, basis: h.basis))
        if let turns = h.turns { parts.append(plural(turns, "turn")) }
        if let k = h.tokensK { parts.append(spokenTokens(k)) }
        if let pct = h.ctxPct { parts.append("context \(pct) percent full") }
        parts.append(plural(h.asks, "ask"))
        parts.append(plural(h.refusals, "refusal"))
        parts.append("attempt \(h.attempts)")
        if h.returns > 0 {
            parts.append(h.returns == 1 ? "sent back once"
                                        : "sent back \(h.returns) times")
        }
        if let fixes = h.fixRounds {
            parts.append(plural(fixes, "fix round"))
        } else {
            parts.append("fix rounds not counted")
        }
        if let n = h.failedCalls, n > 0 {
            let calls = plural(n, "failed tool call")
            parts.append(failureWord(h.failedKind).map { "\(calls), mostly \($0)" }
                         ?? calls)
        }
        if !h.effort.isEmpty { parts.append("effort \(h.effort)") }
        return parts.joined(separator: ", ") + "."
    }

    // MARK: - pieces

    static func sizeWord(_ sizeClass: String) -> String {
        sizeClass.isEmpty ? "UNSIZED" : sizeClass.uppercased()
    }

    static func sizeSentence(_ sizeClass: String, basis: String) -> String {
        let judged = basis == "project" ? "judged against this project"
                                        : "judged against defaults"
        switch sizeClass {
        case "typical": return "Typical run, \(judged)"
        case "large": return "Large run, \(judged)"
        case "worrying": return "Worrying run, \(judged)"
        default: return "Unsized run"
        }
    }

    /// The words for the daemon's closed set of failure kinds
    /// (`tool_trail.RUN_FAILURE_KINDS`); `nil` for any other string, so a newer
    /// daemon's kind draws the count alone, never a raw key.
    static func failureWord(_ kind: String) -> String? {
        switch kind {
        case "blocked": return "blocked"
        case "bad_input": return "bad tool input"
        case "module_missing": return "missing module"
        case "not_found": return "command not found"
        case "shell_exit": return "failing commands"
        case "tool_server": return "tool-server errors"
        case "other": return "other errors"
        default: return nil
        }
    }

    /// `840k` under a million tokens, `2.1M` from there.
    static func tokens(_ k: Int) -> String {
        if k < 1000 { return "\(k)k" }
        return String(format: "%.1fM", Double(k) / 1000)
    }

    static func spokenTokens(_ k: Int) -> String {
        if k < 1000 { return "\(k) thousand tokens" }
        return String(format: "%.1f million tokens", Double(k) / 1000)
    }

    static func plural(_ n: Int, _ noun: String) -> String {
        n == 1 ? "1 \(noun)" : "\(n) \(noun)s"
    }
}

/// How much a finished card's change can hurt: one closed word the daemon
/// decided once, from the paths the run changed (`change_risk.py`). This
/// file only spells it, so the Mac and the phone read the same words.
/// An unknown value (a newer daemon's fourth label) gives `nil` and draws
/// nothing, never a raw string. The word comes first in `text`, so the
/// label reads without colour; `warns` is a second signal, never the only
/// one. Foundation only: the colour choice stays in the views.
enum ChangeRiskLabel {
    /// The mark word for the card's one-line view, `nil` for no label.
    static func word(_ raw: String) -> String? {
        switch raw {
        case "docs": return "DOCS"
        case "ordinary": return "ORDINARY"
        case "sensitive": return "SENSITIVE"
        default: return nil
        }
    }

    /// The full line for the card and its window, `nil` for no label.
    static func text(_ raw: String) -> String? {
        switch raw {
        case "docs": return "DOCS · documentation only"
        case "ordinary": return "ORDINARY · no sensitive path"
        case "sensitive": return "SENSITIVE · touches a sensitive path"
        default: return nil
        }
    }

    /// The line for VoiceOver, `nil` for no label.
    static func spoken(_ raw: String) -> String? {
        switch raw {
        case "docs": return "change: documentation only"
        case "ordinary": return "change: no sensitive path"
        case "sensitive": return "change: touches a sensitive path"
        default: return nil
        }
    }

    /// True for the one label worth a slower look.
    static func warns(_ raw: String) -> Bool { raw == "sensitive" }
}
