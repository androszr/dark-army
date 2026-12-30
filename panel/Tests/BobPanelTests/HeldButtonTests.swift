import XCTest
@testable import BobPanel

/// The sentence beside a held Save button, and the promise that it and the
/// gate are one computation rather than two that can drift apart.
final class HeldButtonTests: XCTestCase {

    /// Only the truncated editor is disabled. A fetch that wrote both fields
    /// would drop keystrokes in the live sibling.
    @MainActor
    func testFetchedCardDoesNotClobberAnUntruncatedSibling() {
        let model = CardWindowModel(id: "a")
        model.editor.draft.prompt = "typed while waiting"
        model.editor.draft.promptTruncated = false
        model.editor.draft.summary = "preview"
        model.editor.draft.summaryTruncated = true
        model.editor.draft.title = "A card"
        XCTAssertEqual(model.saveHoldReason, "Waiting for the full description")
        var full = BoardCard()
        full.prompt = "server prompt"
        full.summary = "full description"
        model.applyFetchedCard(full)
        XCTAssertEqual(model.editor.draft.prompt, "typed while waiting")
        XCTAssertFalse(model.editor.draft.promptTruncated)
        XCTAssertEqual(model.editor.draft.summary, "full description")
        XCTAssertFalse(model.editor.draft.summaryTruncated)
        XCTAssertNil(model.saveHoldReason)
    }

    /// A card whose snapshot copy is truncated is not "edited" once the full
    /// text lands: the baseline is the fetched text, so the Waits on Open
    /// link stays live and Discard never writes the cut copy back.
    @MainActor
    func testOpenedDraftReadsTheFetchedFullText() {
        let model = CardWindowModel(id: "a")
        var live = BoardCard()
        live.prompt = "cut copy"
        live.promptTruncated = true
        live.summary = "cut summary"
        live.summaryTruncated = true
        model.editor.draft = BoardDraft(live)
        XCTAssertEqual(model.openedDraft(for: live).prompt, "cut copy")
        var full = live
        full.prompt = "the whole instructions"
        full.promptTruncated = false
        full.summary = "the whole summary"
        full.summaryTruncated = false
        model.applyFetchedCard(full)
        let opened = model.openedDraft(for: live)
        XCTAssertEqual(opened.prompt, model.editor.draft.prompt)
        XCTAssertEqual(opened.summary, model.editor.draft.summary)
        XCTAssertFalse(opened.promptTruncated)
    }

    /// A long card as the snapshot sends it, and the same card read whole.
    @MainActor
    private func longCard(_ revision: Int, title: String, prompt: String)
        -> (cut: BoardCard, full: BoardCard) {
        var full = BoardCard()
        full.id = "a"
        full.title = title
        full.prompt = prompt
        full.revision = revision
        var cut = full
        cut.prompt = "cut copy"
        cut.promptTruncated = true
        return (cut, full)
    }

    /// Somebody else changed a long card while words were typed for it: the
    /// number Save guards with stays, so the Save is refused and merged.
    @MainActor
    func testAChangedCardKeepsTheNumberATypedFormWasOpenedAt() {
        let old = longCard(6, title: "Old", prompt: "old words")
        let new = longCard(7, title: "Theirs", prompt: "new words")
        let model = CardWindowModel(card: old.cut)
        model.applyFetchedCard(old.full)
        XCTAssertEqual(model.editor.draft.revision, 6)
        model.editor.draft.summary = "typed"
        model.reopen(new.cut)
        model.applyFetchedCard(new.full)
        XCTAssertEqual(model.editor.draft.revision, 6, "old words would pass as the newest")
        XCTAssertEqual(model.editor.draft.summary, "typed")
        // Changed between the snapshot and the first full read: the words
        // arrive beside what was typed, the number does not.
        let first = CardWindowModel(card: old.cut)
        first.editor.draft.summary = "typed"
        first.applyFetchedCard(new.full)
        XCTAssertEqual(first.editor.draft.prompt, "new words")
        XCTAssertEqual(first.editor.draft.summary, "typed")
        XCTAssertFalse(first.editor.draft.promptTruncated)
        XCTAssertEqual(first.editor.draft.revision, 6)
        // Nothing the form shows had changed: the number moves.
        let same = CardWindowModel(card: old.cut)
        same.editor.draft.summary = "typed"
        same.applyFetchedCard(longCard(7, title: "Old", prompt: "new words").full)
        XCTAssertEqual(same.editor.draft.revision, 7)
    }

    /// Cancel never puts back full text read before the card changed.
    @MainActor
    func testCancelHoldsSaveUntilTheNewWordsAreRead() {
        let old = longCard(6, title: "Old", prompt: "old words")
        let new = longCard(7, title: "Old", prompt: "new words")
        let model = CardWindowModel(card: old.cut)
        model.applyFetchedCard(old.full)
        model.editor.draft.title = "typed"
        model.take(new.cut)
        model.putBack(new.cut)
        XCTAssertEqual(model.saveHoldReason, "Waiting for the full instructions")
        XCTAssertNotEqual(model.editor.draft.prompt, "old words")
        model.applyFetchedCard(new.full)
        XCTAssertNil(model.saveHoldReason)
        XCTAssertEqual(model.editor.draft.prompt, "new words")
        XCTAssertEqual(model.editor.draft.revision, 7)
        // Reopened with only a message typed, the form follows the card.
        let later = longCard(8, title: "Theirs", prompt: "later words")
        model.message = "not sent yet"
        model.reopen(later.cut)
        model.applyFetchedCard(later.full)
        XCTAssertEqual(model.editor.draft.title, "Theirs")
        XCTAssertEqual(model.editor.draft.prompt, "later words")
        XCTAssertEqual(model.editedFields(later.cut), [])
        XCTAssertEqual(model.message, "not sent yet")
    }

    /// A merged Save leaves the other person's words in the form.
    @MainActor
    func testAMergedSaveTakesTheirWordsIntoTheForm() {
        let model = CardWindowModel(card: longCard(6, title: "Old", prompt: "words").full)
        model.editor.draft.summary = "mine"
        model.settle(theirs: ["revision": "7", "title": "Theirs", "summary": "",
                              "prompt": "words"], sent: ["summary": "mine"])
        XCTAssertEqual(model.editor.draft.title, "Theirs")
        XCTAssertEqual(model.editor.draft.summary, "mine")
        XCTAssertEqual(model.editor.seeded["title"], "Theirs")
        XCTAssertEqual(model.editor.seeded["summary"], "mine")
        // A box typed in meanwhile keeps what was typed.
        model.editor.draft.title = "typed since"
        model.settle(theirs: ["title": "Theirs again"], sent: ["summary": "mine"])
        XCTAssertEqual(model.editor.draft.title, "typed since")
    }

    /// A card sent whole ignores a stale fetched copy.
    @MainActor
    func testOpenedDraftIgnoresFetchedTextForAWholeCard() {
        let model = CardWindowModel(id: "a")
        model.editor.fetchedPrompt = "stale"
        var live = BoardCard()
        live.prompt = "whole"
        XCTAssertEqual(model.openedDraft(for: live).prompt, "whole")
    }

    @MainActor
    func testPreparingSaysBobIsStillWriting() {
        let state = BoardState()
        state.editor.draft.title = "A card"
        XCTAssertEqual(state.saveHoldReason(preparing: true),
                       "Dark Army is still writing the instructions")
    }

    @MainActor
    func testStagingInFlightSaysStillCopyingFiles() {
        let state = BoardState()
        state.editor.draft.title = "A card"
        state.stagingId = "abcd-efgh"
        state.beginStaging(for: "abcd-efgh")
        XCTAssertEqual(state.saveHoldReason(preparing: false), "Still copying files")
        state.endStaging(for: "abcd-efgh")
        XCTAssertNil(state.saveHoldReason(preparing: false))
    }

    @MainActor
    func testComposerSavingSaysAddingTheCard() {
        let state = BoardState()
        state.editor.draft.title = "A card"
        state.composerSaving = true
        XCTAssertEqual(state.saveHoldReason(preparing: false), "Adding the card…")
    }

    /// Precedence, and the reason it is a decision rather than an `||` order:
    /// a drop onto an unnamed composer makes both true at once, and naming
    /// the copy would tell the person to wait for something that will not
    /// unhold the button.
    @MainActor
    func testBlankTitleOutranksACopyInFlight() {
        let state = BoardState()
        state.stagingId = "abcd-efgh"
        state.beginStaging(for: "abcd-efgh")
        XCTAssertEqual(state.saveHoldReason(preparing: false), "Name it first")
    }

    /// The test that fails if somebody re-adds a term to one and not the other.
    @MainActor
    func testHeldAndReasonCannotDrift() {
        let configurations: [(String, Bool, (BoardState) -> Void)] = [
            ("blank title", false, { _ in }),
            ("titled draft", false, { $0.editor.draft.title = "A card" }),
            ("truncated prompt", false, {
                $0.editor.draft.title = "A card"
                $0.editor.draft.promptTruncated = true
            }),
            ("truncated summary", false, {
                $0.editor.draft.title = "A card"
                $0.editor.draft.summaryTruncated = true
            }),
            ("preparing", true, { $0.editor.draft.title = "A card" }),
            ("copy in flight", false, {
                $0.editor.draft.title = "A card"
                $0.stagingId = "abcd-efgh"
                $0.beginStaging(for: "abcd-efgh")
            }),
            ("composer saving", false, {
                $0.editor.draft.title = "A card"
                $0.composerSaving = true
            }),
        ]
        for (label, preparing, arrange) in configurations {
            let state = BoardState()
            arrange(state)
            XCTAssertEqual(state.saveHeld(preparing: preparing),
                           state.saveHoldReason(preparing: preparing) != nil,
                           "gate and sentence disagree for \(label)")
        }
    }
}
