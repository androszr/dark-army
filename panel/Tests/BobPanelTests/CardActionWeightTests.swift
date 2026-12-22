import AppKit
import XCTest
@testable import BobPanel

/// One outlined verb per card, chosen by its column, tabled.
///
/// `plans/2026-09-20-one-primary-button-per-card.md`. The rule is a pure
/// static over the daemon's column id; both card faces read it and neither
/// re-derives it, so this file is the whole decision.
final class CardActionWeightTests: XCTestCase {

    private let columns = ["prep", "backlog", "in_progress", "done"]
    private let verbs: [CardActionWeight.Verb] = [.refine, .start, .startHere, .done, .reviewMerge, .fix, .answer]

    /// Refine in Prep, START in Backlog, Done in In progress, none in Done.
    func testFixLeadsADoneCardWhoseMergeStandsStopped() {
        XCTAssertEqual(CardActionWeight.primary(column: "done", reviewMergeOffered: true,
                                                fixOffered: true), .fix)
        XCTAssertEqual(CardActionWeight.primary(column: "done", reviewMergeOffered: true),
                       .reviewMerge)
        XCTAssertEqual(CardActionWeight.primary(column: "backlog", fixOffered: true), .start)
    }

    func testTheMergeWordAndTheBranchLine() {
        XCTAssertEqual(CardMerge.statusWord(mergeState: "merged"), "MERGED")
        XCTAssertEqual(CardMerge.statusWord(mergeState: "conflict"), "CONFLICT")
        XCTAssertEqual(CardMerge.statusWord(mergeState: "conflict", fixRunning: true), "FIXING…")
        XCTAssertNil(CardMerge.statusWord(mergeState: ""))
        XCTAssertFalse(CardMerge.fixOffered(mergeState: "conflict", daemonOffers: true,
                                            fixRunning: true))
        XCTAssertTrue(CardMerge.fixOffered(mergeState: "conflict", daemonOffers: true))
        XCTAssertEqual(CardMerge.branchLine(branch: "", mergeState: "merged"),
                       "On main — its branch was merged and deleted")
        XCTAssertEqual(CardMerge.branchLine(branch: "card/ab", mergeState: ""),
                       "Branch card/ab — not on main yet")
        XCTAssertNil(CardMerge.branchLine(branch: "", mergeState: ""))
    }

    /// A card waiting on a decision outlines Answer in every column but Done,
    /// where the screen offers it; Refine, Start and Done then draw dim, and the Done column does not move.
    func testAnswerLeadsACardWaitingOnADecisionOutsideDone() {
        XCTAssertEqual(CardActionWeight.primary(column: "in_progress", answerOffered: true), .answer)
        XCTAssertEqual(CardActionWeight.primary(column: "in_progress"), .done)
        XCTAssertFalse(CardActionWeight.isPrimary(.done, column: "in_progress", answerOffered: true))
        XCTAssertTrue(CardActionWeight.isPrimary(.answer, column: "in_progress", answerOffered: true))
        XCTAssertFalse(CardActionWeight.isPrimary(.answer, column: "in_progress"))
        XCTAssertEqual(CardActionWeight.primary(column: "prep", answerOffered: true), .answer)
        XCTAssertEqual(CardActionWeight.primary(column: "prep", kind: "scout", answerOffered: true), .answer)
        XCTAssertEqual(CardActionWeight.primary(column: "backlog", kind: "scout", answerOffered: true), .answer)
        XCTAssertFalse(CardActionWeight.isPrimary(.refine, column: "prep", answerOffered: true))
        XCTAssertFalse(CardActionWeight.isPrimary(.start, column: "prep", kind: "scout", answerOffered: true))
        XCTAssertFalse(CardActionWeight.isPrimary(.start, column: "backlog", answerOffered: true))
        // Delete still outranks Answer in Prep.
        XCTAssertEqual(CardActionWeight.primary(column: "prep", answerOffered: true, deleteOffered: true), .delete)
        XCTAssertEqual(CardActionWeight.primary(column: "backlog", answerOffered: true), .answer)
        XCTAssertNil(CardActionWeight.primary(column: "done", answerOffered: true))
        XCTAssertEqual(CardActionWeight.primary(column: "done", reviewMergeOffered: true,
                                                answerOffered: true), .reviewMerge)
        XCTAssertEqual(CardActionWeight.primary(column: "done", fixOffered: true,
                                                answerOffered: true), .fix)
    }

    /// A Prep card whose refinement found nothing to plan outlines Delete
    /// instead of Refine (or a scout's Start); no other column takes it.
    func testDeleteLeadsAPrepCardWhoseRefinementFoundNothingToPlan() {
        XCTAssertEqual(CardActionWeight.primary(column: "prep", deleteOffered: true), .delete)
        XCTAssertEqual(CardActionWeight.primary(column: "prep", kind: "scout", deleteOffered: true), .delete)
        XCTAssertEqual(CardActionWeight.primary(column: "prep"), .refine)
        XCTAssertFalse(CardActionWeight.isPrimary(.refine, column: "prep", deleteOffered: true))
        XCTAssertTrue(CardActionWeight.isPrimary(.delete, column: "prep", deleteOffered: true))
        XCTAssertFalse(CardActionWeight.isPrimary(.delete, column: "prep"))
        XCTAssertEqual(CardActionWeight.primary(column: "backlog", deleteOffered: true), .start)
        XCTAssertEqual(CardActionWeight.primary(column: "in_progress", deleteOffered: true), .done)
        XCTAssertNil(CardActionWeight.primary(column: "done", deleteOffered: true))
    }

    func testTheTable() {
        XCTAssertEqual(CardActionWeight.primary(column: "prep"), .refine)
        XCTAssertEqual(CardActionWeight.primary(column: "backlog"), .start)
        XCTAssertEqual(CardActionWeight.primary(column: "in_progress"), .done)
        XCTAssertNil(CardActionWeight.primary(column: "done"))
    }

    /// An id the daemon does not speak outlines nothing.
    func testUnknownColumnsHaveNoPrimary() {
        XCTAssertNil(CardActionWeight.primary(column: ""))
        XCTAssertNil(CardActionWeight.primary(column: "bogus"))
    }

    /// The own-terminal HERE stays secondary everywhere.
    func testStartHereIsNeverPrimary() {
        for column in columns {
            XCTAssertFalse(CardActionWeight.isPrimary(.startHere, column: column), column)
        }
    }

    /// `isPrimary` is the table: exactly one true per column that has a
    /// primary, none in Done.
    func testIsPrimaryAgreesWithTheTable() {
        for column in columns {
            let expected = CardActionWeight.primary(column: column)
            var trues = 0
            for verb in verbs {
                let primary = CardActionWeight.isPrimary(verb, column: column)
                XCTAssertEqual(primary, verb == expected, "\(column) \(verb)")
                if primary { trues += 1 }
            }
            XCTAssertEqual(trues, column == "done" ? 0 : 1, column)
        }
    }

    /// Done outlines Review & merge when the card offers it, and nothing
    /// otherwise; no other column ever does.
    func testDoneOutlinesReviewAndMergeOnlyWhereOffered() {
        XCTAssertEqual(CardActionWeight.primary(column: "done", reviewMergeOffered: true),
                       .reviewMerge)
        XCTAssertNil(CardActionWeight.primary(column: "done", reviewMergeOffered: false))
        XCTAssertTrue(CardActionWeight.isPrimary(.reviewMerge, column: "done",
                                                 reviewMergeOffered: true))
        XCTAssertFalse(CardActionWeight.isPrimary(.done, column: "done",
                                                  reviewMergeOffered: true))
        for column in ["prep", "backlog", "in_progress", "", "bogus"] {
            XCTAssertNotEqual(CardActionWeight.primary(column: column,
                                                       reviewMergeOffered: true),
                              .reviewMerge, column)
        }
    }

    /// A scout in Prep outlines START, because it has no plan to refine.
    func testScoutInPrepOutlinesStart() {
        XCTAssertEqual(CardActionWeight.primary(column: "prep", kind: "scout"), .start)
        XCTAssertEqual(CardActionWeight.primary(column: "prep"), .refine)
    }

    /// A scout in every other column answers as a build card.
    func testScoutInOtherColumnsAnswersAsBuild() {
        XCTAssertEqual(CardActionWeight.primary(column: "backlog", kind: "scout"), .start)
        XCTAssertEqual(CardActionWeight.primary(column: "in_progress", kind: "scout"), .done)
        XCTAssertNil(CardActionWeight.primary(column: "done", kind: "scout"))
    }

    /// While somebody is still working a card, In progress outlines Answer
    /// where it is offered and nothing else; no other column reads it.
    func testAWorkedOnCardOffersNoDone() {
        XCTAssertNil(CardActionWeight.primary(column: "in_progress", working: true))
        XCTAssertNil(CardActionWeight.primary(column: "in_progress", kind: "scout", working: true))
        XCTAssertFalse(CardActionWeight.isPrimary(.done, column: "in_progress", working: true))
        XCTAssertEqual(CardActionWeight.primary(column: "in_progress", answerOffered: true,
                                                working: true), .answer)
        XCTAssertEqual(CardActionWeight.primary(column: "in_progress", working: false), .done)
        XCTAssertEqual(CardActionWeight.primary(column: "prep", working: true), .refine)
        XCTAssertEqual(CardActionWeight.primary(column: "prep", deleteOffered: true,
                                                working: true), .delete)
        XCTAssertEqual(CardActionWeight.primary(column: "backlog", working: true), .start)
        XCTAssertNil(CardActionWeight.primary(column: "done", working: true))
    }

    func testEveryVerbHasASymbolThatExists() {
        for verb in verbs + [.delete] {
            let name = CardActionWeight.icon(verb)
            XCTAssertNotNil(NSImage(systemSymbolName: name, accessibilityDescription: nil),
                            "\(verb) \(name)")
        }
        XCTAssertEqual(CardActionWeight.icon(.done), "checkmark")
        XCTAssertEqual(CardActionWeight.icon(.answer), "arrowshape.turn.up.left")
        XCTAssertEqual(CardActionWeight.icon(.startHere), CardActionWeight.icon(.start))
    }

    /// Only a reading of "stopped" offers a new Done: nil (an older Mac)
    /// never does, on the window or on the phone.
    func testAMissingReadingNeverOffersDone() {
        XCTAssertFalse(CardActionWeight.turnOver(beingWorked: nil))
        XCTAssertFalse(CardActionWeight.turnOver(beingWorked: true))
        XCTAssertTrue(CardActionWeight.turnOver(beingWorked: false))
        XCTAssertTrue(CardActionWeight.closeArms(linkState: "live"))
        XCTAssertFalse(CardActionWeight.closeArms(linkState: "ended"))
        XCTAssertFalse(CardActionWeight.closeArms(linkState: ""))
    }
}
