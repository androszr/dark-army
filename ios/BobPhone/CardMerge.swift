import Foundation

/// Which review-and-merge controls a Done card offers, and the words on them
/// — the same rule on the Mac and the phone.
///
/// `plans/2026-10-03-review-and-merge-done-card.md`. A Done card whose branch
/// the daemon remembers shows **MERGE** (armed, then confirmed), **Fix** where
/// a merge stopped on a conflict, failed checks, unsaved edits on main or
/// uncommitted work in the card's own folder, and **Run review**; the
/// daemon decides everything else (the hand-check, the folder, the main
/// checkout) at the press and re-checks it when each verb fires, so these
/// functions only hide a control that cannot succeed. `mergeState` is the
/// card's published `merge_state` (`""`, `merging`, `queued`, `blocked`,
/// `unsaved`, `folder_dirty`, `conflict`, `checks_failed`, `merged`); `manualDue` is the daemon's own
/// `manual_check_due`. **Pure**: Foundation only, column ids as the daemon's
/// plain strings. Copied byte-equal into `ios/BobPhone/CardMerge.swift` and
/// pinned by `host/tests/test_card_merge_rule.py`; tabled in
/// `panel/Tests/BobPanelTests/BoardMergeVerbTests.swift`.
enum CardMerge {
    /// The states the Fix press answers: a conflict, failed checks,
    /// `unsaved` — the main checkout's unsaved edits clash with the merge —
    /// or `folder_dirty` — the card's own folder holds uncommitted work.
    static let fixStates: Set<String> = ["conflict", "checks_failed", "unsaved", "folder_dirty"]
    /// The states in which MERGE is offered: nothing yet, or a stop.
    static let openStates: Set<String> = ["", "blocked", "unsaved", "folder_dirty", "conflict", "checks_failed"]
    /// The stops a card's merge line is drawn amber for.
    static let stopStates: Set<String> = ["blocked", "unsaved", "folder_dirty", "conflict", "checks_failed"]

    /// MERGE: a Done card with a recorded branch, not merged, not mid-merge,
    /// no hand-check due, **and the daemon's own fact** (`merge_offered` on
    /// the card: the gate without its busy rungs, which alone knows a Failed
    /// hand-check). A daemon that publishes no such key reads as `false`, so
    /// nothing is offered against an older one.
    static func offered(column: String, branch: String, mergeState: String,
                        manualDue: Bool, daemonOffers: Bool) -> Bool {
        daemonOffers && column == "done" && !branch.isEmpty && !manualDue
            && openStates.contains(mergeState)
    }

    /// Fix: only where a merge stopped on a conflict, failed checks,
    /// unsaved edits on main or uncommitted work in the folder, and
    /// the daemon would still take the card (`daemonOffers`).
    static func fixOffered(mergeState: String, daemonOffers: Bool,
                           fixRunning: Bool = false) -> Bool {
        daemonOffers && fixStates.contains(mergeState) && !fixRunning
    }

    /// The merge's state as one word on the card's line — `nil` where
    /// nothing has happened. A Fix helper at work reads `FIXING…`, never a
    /// second Fix.
    static func statusWord(mergeState: String, fixRunning: Bool = false) -> String? {
        if fixRunning { return "FIXING…" }
        switch mergeState {
        case "merged": return "MERGED"
        case "merging": return "MERGING…"
        case "queued": return "MERGE QUEUED"
        case "conflict": return "CONFLICT"
        case "checks_failed": return "CHECKS FAILED"
        case "unsaved": return "UNSAVED ON MAIN"
        case "folder_dirty": return "UNCOMMITTED IN FOLDER"
        case "blocked": return "MERGE STOPPED"
        default: return nil
        }
    }

    /// Where the card's work lives, for the opened card: its branch while it
    /// is not on main, or that it is on main (and whether the branch is
    /// still kept). `nil` for a card that never had a branch.
    static func branchLine(branch: String, mergeState: String) -> String? {
        if mergeState == "merged" {
            return branch.isEmpty
                ? "On main — its branch was merged and deleted"
                : "On main — merged; branch \(branch) is still kept"
        }
        if !branch.isEmpty { return "Branch \(branch) — not on main yet" }
        return nil
    }

    /// Run review: a Done card with a recorded branch, no review running,
    /// no hand-check due and the daemon's fact.
    static func reviewOffered(column: String, branch: String,
                              reviewRunning: Bool, manualDue: Bool,
                              daemonOffers: Bool) -> Bool {
        daemonOffers && column == "done" && !branch.isEmpty && !reviewRunning
            && !manualDue
    }

    /// Review & merge: a Done card with a recorded branch, no review-and-merge
    /// running or waiting, and the daemon's own fact (`review_merge_offered`:
    /// the gate with the hand-check open steps allowed, so it is offered
    /// **while a manual check is still needed** too). Absent key reads false.
    static func reviewMergeOffered(column: String, branch: String,
                                   running: Bool, daemonOffers: Bool) -> Bool {
        daemonOffers && column == "done" && !branch.isEmpty && !running
    }

    /// Review & merge's words: dim `Reviewing…` while it runs (no button),
    /// the confirming question once armed (it ends in a merge onto main).
    static func reviewMergeLabel(running: Bool, armed: Bool) -> String {
        if running { return "Reviewing…" }
        return armed ? "Review and merge into main?" : "Review & merge"
    }

    /// A running press's dim words: `Queued · 2nd in line` while it waits
    /// its turn behind another card of the project (`review_merge_place`
    /// above 0), `Reviewing…` once its own helper has the turn. Without it a
    /// second card pressed at once read as running when it was only queued.
    static func reviewMergeRunningLabel(place: Int) -> String {
        guard place > 0 else { return reviewMergeLabel(running: true, armed: false) }
        let tens = place % 100
        let suffix: String
        if (11...13).contains(tens) {
            suffix = "th"
        } else {
            switch place % 10 {
            case 1: suffix = "st"
            case 2: suffix = "nd"
            case 3: suffix = "rd"
            default: suffix = "th"
            }
        }
        return "Queued · \(place)\(suffix) in line"
    }

    /// The running words with the review's time-left guess after them
    /// (`RunEstimate.timeLeft` of `review_merge_estimate`): `Reviewing… ·
    /// ~6 min left`. A queued press, or no guess, keeps the plain words.
    static func reviewMergeRunningLabel(place: Int, timeLeft: String?) -> String {
        let base = reviewMergeRunningLabel(place: place)
        guard place <= 0, let timeLeft, !timeLeft.isEmpty else { return base }
        return base + " · " + timeLeft
    }

    /// The Merge button's words: inert `Merging…` while the daemon works,
    /// the confirming question once armed.
    static func mergeLabel(mergeState: String, armed: Bool) -> String {
        if mergeState == "merging" { return "Merging…" }
        return armed ? "Merge into main?" : "Merge"
    }

    /// The Fix button's words.
    static func fixLabel(armed: Bool) -> String {
        armed ? "Fix the merge?" : "Fix"
    }

    /// The review line under the card: running, or the verdict with the
    /// stale suffix where the branch moved since the version judged. `nil`
    /// for no review at all.
    static func verdictLine(verdict: String, running: Bool, current: Bool) -> String? {
        if running { return "Review running…" }
        let word: String
        switch verdict {
        case "ship": word = "SHIP"
        case "stop": word = "STOP"
        default: return nil
        }
        return "Review: " + word + (current ? "" : " — reviewed at an earlier version")
    }
}
