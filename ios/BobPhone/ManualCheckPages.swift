import Foundation

/// The phone's own grouping of the Mac's one list of checks, and what a
/// verdict's receipt says. `ManualCheckRules` stays byte-equal with the Mac's,
/// so what is only the phone's lives here. Pinned by `ManualCheckPagesTests`
/// and `test_phone_decide_bars.py`.
enum ManualCheckPages {
    /// Under this many characters a `steps_preview` is whole.
    static let previewCut = 400

    static let thing = "Checks"
    static let title = "Checks for you"
    static let searchPrompt = "search title, steps, outcome"
    static let truncatedLine = "Older checks are on your Mac."
    static let recordOnMacLine =
        "Record this check on your Mac. It does not take it from the phone."
    static let notRecordedLine = "Not recorded yet. It waits for your Mac."

    static let segments: [(id: String, title: String)] = [
        ("open", "Open"), ("passed", "Passed"), ("failed", "Failed"),
    ]
    static let emptyLines = [
        "open": "No open checks.", "passed": "No passed checks.",
        "failed": "No failed checks.",
    ]

    struct Pages: Equatable {
        var open: [ManualCheckEntry] = []
        /// Settled by a merge with nobody looking, or a file out of shape.
        var never: [ManualCheckEntry] = []
        var passed: [ManualCheckEntry] = []
        var failed: [ManualCheckEntry] = []

        func shown(_ segment: String) -> [ManualCheckEntry] {
            switch segment {
            case "passed": return passed
            case "failed": return failed
            default: return open
            }
        }
    }

    /// Every entry lands in exactly one list, newest first.
    static func pages(_ entries: [ManualCheckEntry]) -> Pages {
        var out = Pages()
        for entry in ManualCheckRules.openFirst(entries) {
            switch groupName(entry) {
            case "Open": out.open.append(entry)
            case "Passed": out.passed.append(entry)
            case "Failed": out.failed.append(entry)
            default: out.never.append(entry)
            }
        }
        return out
    }

    static func groupName(_ entry: ManualCheckEntry) -> String {
        if entry.malformed { return "Never checked" }
        if ManualCheckRules.isOpen(entry) { return "Open" }
        switch entry.status {
        case "passed": return "Passed"
        case "failed": return "Failed"
        default: return "Never checked"
        }
    }

    /// The numbers on the segments; none before the list was read.
    static func counts(_ pages: Pages?) -> [String: String] {
        guard let pages else { return [:] }
        return ["open": "\(pages.open.count)", "passed": "\(pages.passed.count)",
                "failed": "\(pages.failed.count)"]
    }

    static func neverTitle(_ count: Int) -> String { "Never checked (\(count))" }

    /// How many steps, only where the preview was not cut.
    static func stepCount(_ preview: String) -> Int? {
        guard preview.count < previewCut else { return nil }
        let count = CardCheckRule.steps(preview).count
        return count > 0 ? count : nil
    }

    /// `"40 min"`, `"3 h"`, `"yesterday"`, `"5 days"`; `""` where the file's
    /// time cannot be read.
    static func age(_ created: String, now: Double) -> String {
        let made = ManualCheckRules.moment(created)
        guard made > 0 else { return "" }
        let minutes = max(1, Int((now - made) / 60))
        if minutes < 60 { return "\(minutes) min" }
        let hours = minutes / 60
        if hours < 24 { return "\(hours) h" }
        if hours < 48 { return "yesterday" }
        return "\(hours / 24) days"
    }

    /// `"project · 3 steps · 1 h"`, and the group for a search hit.
    static func detail(_ entry: ManualCheckEntry, now: Double,
                       grouped: Bool = false) -> String {
        var parts: [String] = []
        if !entry.project.isEmpty { parts.append(entry.project) }
        if let steps = stepCount(entry.stepsPreview) {
            parts.append(steps == 1 ? "1 step" : "\(steps) steps")
        }
        let old = age(entry.created, now: now)
        if !old.isEmpty { parts.append(old) }
        if grouped { parts.append("in \(groupName(entry))") }
        return parts.joined(separator: " · ")
    }

    /// A search reply is drawn only while its words are still the typed ones.
    static let cutLine = "These steps are cut off. The rest is in the check on your Mac."

    /// Whether the list's preview lost the end of the steps.
    static func cutOff(preview: String) -> Bool { preview.count >= previewCut }

    /// "Passed with a note…" is for a check with no press held, queued or
    /// recorded.
    static func offersNote(_ verdict: Verdict, held: Bool) -> Bool {
        if held { return false }
        switch verdict {
        case .none, .refused: return true
        case .waiting, .recorded: return false
        }
    }

    static func accepts(asked: String, current: String) -> Bool { asked == current }

    enum Verdict: Equatable {
        case none
        /// Pressed and not answered yet: never drawn as recorded.
        case waiting
        case recorded(String)
        case refused(String)
    }

    /// What the newest press of a verdict says. `state` is the receipt's, nil
    /// for no press; `status` the verdict it carried.
    static func verdict(state: String?, status: String, words: String,
                        unconfirmed: String) -> Verdict {
        guard let state else { return .none }
        if state == "done" { return .recorded(status) }
        if DecisionWalk.refused(state: state, words: words, unconfirmed: unconfirmed) {
            return .refused(words)
        }
        return .waiting
    }
}
