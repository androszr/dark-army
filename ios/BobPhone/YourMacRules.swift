import Foundation

// The connection words of Your Mac and of its Menu row
// (`docs/phone-contract.md`, *Your Mac*). Foundation only, with
// `PillRule.swift` beside it. The caller decides "silent" with `LinkStanding`,
// so the thresholds are the top bar's.

enum YourMacRules {
    static func title(silent: Bool, away: Bool, unpaired: Bool) -> String {
        if silent || unpaired { return "Not answering" }
        return away ? "Away, connected" : "Connected"
    }

    /// The line under the title. Not answering, it says only when the Mac was
    /// last heard: the title has said the state.
    static func detail(silent: Bool, unpaired: Bool, lastHeard: Double?, now: Double,
                       facts: String, leaseAhead: Bool) -> String {
        if unpaired { return "This phone is not paired" }
        if silent {
            guard let lastHeard else { return "Not heard from yet" }
            return "Last heard \(age(now - lastHeard)) ago"
        }
        return [facts, leaseAhead ? "away access on" : ""]
            .filter { !$0.isEmpty }.joined(separator: " · ")
    }

    /// The Menu row's one line. A rebuild is claimed only while the Mac
    /// answers: the held picture keeps saying so through the restart.
    static func row(silent: Bool, unpaired: Bool, away: Bool, asOf: Double,
                    now: Double, rebuilding: Bool) -> String {
        if unpaired { return "Not paired" }
        if silent { return PillRule.ageWords(asOf: asOf, now: now) }
        if rebuilding { return "Rebuilding" }
        return title(silent: false, away: away, unpaired: false)
    }

    static func age(_ seconds: Double) -> String {
        let s = Int(max(0, seconds))
        if s < 60 { return "\(s) sec" }
        if s < 3600 { return "\(s / 60) min" }
        if s < 86_400 { return "\(s / 3600) h" }
        return "\(s / 86_400) d"
    }
}
