import Foundation

/// Which one verb a board card outlines, chosen by its column — with one
/// kind-aware exception: a scout in Prep outlines Start, because it has no
/// plan to refine.
///
/// `plans/2026-09-20-one-primary-button-per-card.md`. Two rules: a column
/// names exactly one primary verb — Refine in Prep, Start in Backlog, Done in
/// In progress, Review & merge in Done where the daemon offers it
/// (`review_merge_offered`), none otherwise — and a card whose column's primary is absent
/// (a Backlog card that already has a session, a Prep card already planned)
/// draws **no** primary rather than promoting another: `isPrimary` is false
/// for every other verb, so nothing else ever asks for the outline. Start in
/// a new tab (`.startHere`) is never primary. A card outside Done waiting
/// on the person's decision outlines Answer where the screen offers it
/// (`answerOffered`) - ahead of Refine, Start and Done, the scout's Start
/// included - and those draw dim; without the offer the column's verb stays
/// primary, so an absent Answer promotes nothing. A Prep card whose
/// refinement found nothing to plan (`deleteOffered`, the daemon's
/// `no_work_due`) outlines Delete first, ahead of Answer and Refine. An In
/// progress card somebody is still working on (`working`, the daemon's
/// `being_worked`) outlines Answer where offered and nothing else: Done is
/// the primary again once the turn is over. Foundation only, column ids as the daemon's plain strings,
/// so the phone compiles the same block with no panel column type in reach.
enum CardActionWeight {
    enum Verb: String { case refine, start, startHere, done, reviewMerge, fix, answer, delete, mergeNext }

    /// The one verb a column outlines. `nil` for done (unless the card
    /// offers Review & merge) and any id the daemon does not speak.
    /// Done: Fix where a merge stands stopped and no Fix helper is at work
    /// (the next step), else Review & merge where offered, else Do next where
    /// the Mac offers a waiting card that.
    static func primary(column: String, kind: String = "",
                        reviewMergeOffered: Bool = false,
                        fixOffered: Bool = false,
                        answerOffered: Bool = false,
                        deleteOffered: Bool = false,
                        working: Bool = false,
                        mergeNextOffered: Bool = false) -> Verb? {
        switch column {
        case "prep":
            if deleteOffered { return .delete }
            if answerOffered { return .answer }
            return kind == "scout" ? .start : .refine
        case "backlog": return answerOffered ? .answer : .start
        case "in_progress":
            if answerOffered { return .answer }
            return working ? nil : .done
        case "done":
            if fixOffered { return .fix }
            if reviewMergeOffered { return .reviewMerge }
            return mergeNextOffered ? .mergeNext : nil
        default: return nil
        }
    }

    static func isPrimary(_ verb: Verb, column: String, kind: String = "",
                          reviewMergeOffered: Bool = false,
                          fixOffered: Bool = false,
                          answerOffered: Bool = false,
                          deleteOffered: Bool = false,
                          working: Bool = false,
                          mergeNextOffered: Bool = false) -> Bool {
        primary(column: column, kind: kind, reviewMergeOffered: reviewMergeOffered,
                fixOffered: fixOffered, answerOffered: answerOffered,
                deleteOffered: deleteOffered, working: working,
                mergeNextOffered: mergeNextOffered) == verb
    }

    /// Whether the daemon says this card's assistant has stopped, which is
    /// what offers a new Done. A missing field (an older Mac) offers none.
    static func turnOver(beingWorked: Bool?) -> Bool { beingWorked == false }

    /// Whether the phone's Done & close is armed then confirmed: a live
    /// link is a terminal the press closes.
    static func closeArms(linkState: String) -> Bool { linkState == "live" }

    /// The SF Symbol that stands for a verb where a row draws it as an icon.
    static func icon(_ verb: Verb) -> String {
        switch verb {
        case .start, .startHere: return "play.fill"
        case .refine: return "wand.and.stars"
        case .done: return "checkmark"
        case .answer: return "arrowshape.turn.up.left"
        case .reviewMerge: return "arrow.triangle.merge"
        case .fix: return "wrench.and.screwdriver"
        case .delete: return "trash"
        case .mergeNext: return "arrow.up.to.line"
        }
    }
}
