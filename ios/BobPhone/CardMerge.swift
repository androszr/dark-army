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

    /// The branch a Done card's words may speak of: `""` for a scout (it
    /// writes a report) and a goal (its cards merge one by one). Neither is
    /// ever merged (`merges.SCOUT_CARD_REFUSAL`), so neither may say it waits
    /// for one, or name a button that is not there.
    static func workBranch(_ branch: String, kind: String) -> String {
        kind == "scout" || kind == "goal" ? "" : branch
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

    /// One reason a card in Done is not done yet, in words a person can act
    /// on: what is wrong, why, and what to press.
    struct NotDone: Equatable {
        let headline: String
        let detail: String
        let next: String
    }

    /// Why a card in Done is not done — the root cause the card's Summary
    /// draws above the journey's NOT DONE stop (`CardJourney.notDone` names
    /// the same two causes in a word each). A hand check still due, then
    /// where its branch stands: a merge stopped (and on what), one at work,
    /// a review under way or waiting its turn, a STOP verdict, or simply
    /// not merged. Empty outside Done, and for a card whose work is on main.
    /// `mergeIsYours`: the daemon offers MERGE but not Review & merge (a
    /// stored one-way SHIP), so the next press is Merge, never Review & merge.
    /// `limitsStop`: what a STOP on the test limits alone waits for.
    static func notDoneReasons(column: String, branch: String, mergeState: String,
                               manualDue: Bool, fixRunning: Bool,
                               reviewMergeRunning: Bool, reviewMergePlace: Int,
                               reviewRunning: Bool, verdict: String,
                               mergeIsYours: Bool = false,
                               limitsStop: String = "") -> [NotDone] {
        guard column == "done" else { return [] }
        var why: [NotDone] = []
        if manualDue {
            why.append(NotDone(
                headline: "A manual check is still open",
                detail: "Somebody has to try the change by hand and record whether it passed.",
                next: "Record Passed or Failed under MANUAL CHECK."))
        }
        guard !branch.isEmpty, mergeState != "merged" else { return why }
        let on = "Branch \(branch)"
        if fixRunning {
            why.append(NotDone(
                headline: "The merge is being fixed",
                detail: "An assistant is settling the stopped merge of \(on).",
                next: "Nothing to press — wait for it to finish."))
            return why
        }
        switch mergeState {
        case "conflict":
            why.append(NotDone(
                headline: "The merge stopped on a conflict",
                detail: "\(on) and main changed the same lines, so main was left as it was.",
                next: "Press Fix to have an assistant settle the conflict."))
        case "checks_failed":
            why.append(NotDone(
                headline: "The merge stopped: checks failed",
                detail: "The tests or the build failed on the merged result, so main was left as it was.",
                next: "Press Fix to have an assistant repair it."))
        case "unsaved":
            why.append(NotDone(
                headline: "The merge stopped: main has unsaved edits",
                detail: "Main's folder holds edits nobody committed, so \(on) could not be merged over them.",
                next: "Press Fix to commit them, or commit them yourself, then merge again."))
        case "folder_dirty":
            why.append(NotDone(
                headline: "The merge stopped: uncommitted work in the card's folder",
                detail: "The card's folder holds changes that are not on \(on) yet.",
                next: "Press Fix to commit them, then merge again."))
        case "blocked":
            why.append(NotDone(
                headline: "The merge was stopped",
                detail: "\(on) was not merged; the merge line below says why.",
                next: "Clear what it names, then press Review & merge again."))
        case "merging":
            why.append(NotDone(
                headline: "Merging now",
                detail: "\(on) is being merged into main.",
                next: "Nothing to press — wait for it to finish."))
        case "queued":
            why.append(NotDone(
                headline: "The merge is queued",
                detail: "\(on) waits its turn to be merged into main.",
                next: "Nothing to press — it merges when its turn comes."))
        default:
            if reviewMergePlace > 0 {
                why.append(NotDone(
                    headline: "Waiting in the Review & merge line",
                    detail: "\(on) is number \(reviewMergePlace) in line to be reviewed and merged.",
                    next: "Nothing to press — it starts when its turn comes."))
            } else if reviewMergeRunning || reviewRunning {
                why.append(NotDone(
                    headline: "Being reviewed",
                    detail: "A review of \(on) is running"
                        + (reviewMergeRunning ? "; it merges into main on a SHIP verdict." : "."),
                    next: "Nothing to press — wait for the verdict."))
            } else if verdict == "stop", let limits = limitsReason(limitsStop) {
                why.append(limits)
            } else if verdict == "stop" {
                why.append(NotDone(
                    headline: "The review said STOP",
                    detail: "The review found problems in \(on), so it was not merged into main.",
                    next: "Read the review under Work, fix what it names, then press Review & merge again."))
            } else if mergeIsYours {
                why.append(NotDone(
                    headline: verdict == "ship" ? "Reviewed SHIP — the merge is yours"
                                                : "Not merged into main yet",
                    detail: "\(on) is ready, but it is a one-way change, so Dark Army leaves the merge to you.",
                    next: "Press Merge to merge it into main when you are sure."))
            } else {
                why.append(NotDone(
                    headline: "Not merged into main yet",
                    detail: "The work is finished on \(on), but main does not have it.",
                    next: "Press Review & merge to review it and merge it into main."))
            }
        }
        return why
    }

    /// Why a STOP on the test limits alone is not merged, and what to do;
    /// `nil` (an unknown word too) is an ordinary stop.
    static func limitsReason(_ word: String) -> NotDone? {
        switch word {
        case "approved":
            return NotDone(headline: "Test limits approved. Waiting to merge",
                           detail: "You said yes to the extra tests, the only thing the review stopped on.",
                           next: "Press Review & merge: it checks the card once more and merges it.")
        case "waiting":
            return NotDone(headline: "A test limit waits for your yes",
                           detail: "The review stopped only because the change adds more tests than the limit allows.",
                           next: "Answer the question in your list.")
        case "unasked":
            return NotDone(headline: "A test limit needs your yes",
                           detail: "The review stopped only on the test limits, and nobody has asked you yet.",
                           next: "Have the Chief Agent ask you, or press Review & merge to review it again.")
        case "refused":
            return NotDone(headline: "You kept the test limit",
                           detail: "The change adds more tests than the limit allows.",
                           next: "Have other tests taken out, then press Review & merge again.")
        case "changed":
            return NotDone(headline: "The branch changed after its review",
                           detail: "A yes to its test limits no longer covers it.",
                           next: "Press Review & merge to review it again.")
        default: return nil
        }
    }
}
