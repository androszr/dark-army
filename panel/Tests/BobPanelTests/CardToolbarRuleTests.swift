import XCTest
@testable import BobPanel

/// What stands at the end of the card window's row, and the window's keys.
final class CardToolbarRuleTests: XCTestCase {
    private func board() -> BoardChrome {
        var board = Board()
        board.available = true
        board.dispatchEnabled = true
        board.tools = ["claude"]
        return BoardChrome(board)
    }

    private func reading(_ kind: CardStateKind, short: String = "Words",
                         progress: Double? = nil, left: String = "") -> CardStateReading {
        CardStateReading(kind: kind, headline: "The headline", short: short, detail: "",
                         tone: .plain, progress: progress, timeLeft: left,
                         waitsOnPerson: false)
    }

    /// Every column, kind, link and merge state, worked on, stopped and not
    /// known: the row's verb is the tile's, and the row always has words.
    func testTheRowsVerbIsTheTilesVerbForEveryCard() {
        let chrome = board()
        var verbs: Set<String> = []
        for column in ["prep", "backlog", "in_progress", "done"] {
            for kind in ["", "scout", "goal"] {
                for link in ["", "live", "ended", "dispatching"] {
                    for merge in ["", "merging", "merged", "checks_failed"] {
                        for working in [true, false, nil] as [Bool?] {
                            for offered in [true, false] {
                                var card = BoardCard()
                                card.id = "c"
                                card.column = column
                                card.kind = kind
                                card.linkState = link
                                card.sessionId = link.isEmpty ? "" : "s"
                                card.mergeState = merge
                                card.beingWorked = working
                                card.tool = "claude"
                                card.worktreeBranch = "card/a"
                                card.mergeOffered = offered
                                card.reviewMergeOffered = offered
                                card.decisionDue = offered && column == "in_progress"
                                let tile = CardMainVerb.of(card, board: chrome)
                                    .map(CardMainVerb.word)
                                var facts = CardToolbarRule.Facts()
                                facts.verb = tile
                                let said = CardStateRule.read(card, facts: CardStateFacts(),
                                                              now: 0)
                                let slot = CardToolbarRule.slot(facts, reading: said)
                                XCTAssertEqual(slot.verb, tile)
                                XCTAssertFalse(slot.text.isEmpty, "\(column) \(link) \(merge)")
                                verbs.insert(slot.verb?.rawValue ?? "")
                            }
                        }
                    }
                }
            }
        }
        XCTAssertTrue(verbs.isSuperset(of: ["start", "refine", "done", "reviewMerge",
                                            "fix", "answer", ""]), "\(verbs)")
    }

    func testTheFirstMatchWins() {
        var facts = CardToolbarRule.Facts()
        facts.verb = .start
        facts.approvalOpen = true
        let said = reading(.planned)
        XCTAssertEqual(CardToolbarRule.slot(facts, reading: said), .verb(.start),
                       "an approval waits on the Plan page only")
        facts.page = .tab(.plan)
        XCTAssertEqual(CardToolbarRule.slot(facts, reading: said), .verb(.approve))
        facts.held = .start
        XCTAssertEqual(CardToolbarRule.slot(facts, reading: said), .held(.start))
        facts.page = .edit
        XCTAssertEqual(CardToolbarRule.slot(facts, reading: said), .edit)
    }

    func testAWaitSaysHowFarItIs() {
        var facts = CardToolbarRule.Facts()
        XCTAssertEqual(
            CardToolbarRule.slot(facts, reading: reading(.building, short: "Building",
                                                         progress: 0.4,
                                                         left: "About 12 minutes left")),
            .progress(words: "Building \u{00B7} about 12 minutes left", short: "Building",
                      fraction: 0.4, late: false))
        facts.reviewProgress = 1
        facts.reviewLate = true
        XCTAssertEqual(
            CardToolbarRule.slot(facts, reading: reading(.reviewing, short: "In review")),
            .progress(words: "In review", short: "In review", fraction: 1, late: true))
        facts.sent = .reviewMerge
        XCTAssertEqual(CardToolbarRule.slot(facts, reading: reading(.ready)).text,
                       CardVerbWords.held(.reviewMerge))
        facts = CardToolbarRule.Facts()
        facts.reviewPlace = 2
        XCTAssertEqual(CardToolbarRule.slot(facts, reading: reading(.reviewing)),
                       .line("The headline"))
        XCTAssertEqual(CardToolbarRule.slot(CardToolbarRule.Facts(),
                                            reading: reading(.merged, short: "Merged")),
                       .finished("Merged"))
    }

    func testNeverTwoFilledButtons() {
        XCTAssertTrue(CardToolbarRule.filled(.verb(.start), pageAsks: false))
        XCTAssertFalse(CardToolbarRule.filled(.verb(.answer), pageAsks: true))
        XCTAssertFalse(CardToolbarRule.filled(.held(.start), pageAsks: false))
        XCTAssertTrue(CardToolbarRule.filled(.edit, pageAsks: true))
    }

    func testEverySectionHasTheHomeItsTabSays() {
        // The team stands on Summary here; the phone keeps it with the work.
        XCTAssertEqual(CardToolbarRule.home(of: .collaboration), .summary)
        for section in CardSections.Section.allCases where section != .collaboration {
            let home = CardToolbarRule.home(of: section)
            switch home {
            case .summary: XCTAssertEqual(CardSections.tab(for: section), .summary)
            case .work: XCTAssertEqual(CardSections.tab(for: section), .work)
            case .plan: XCTAssertEqual(CardSections.tab(for: section), .plan)
            case .messages, .edit, .none, .toolbar, .menu: break
            }
        }
        XCTAssertEqual(CardToolbarRule.home(of: .danger), .menu)
        XCTAssertEqual(CardToolbarRule.home(of: .thread), .messages)
    }

    private func key(_ code: UInt16, _ characters: String = "", command: Bool = false,
                     option: Bool = false, shift: Bool = false,
                     typing: Bool = false) -> CardToolbarRule.Key? {
        CardToolbarRule.key(code: code, characters: characters, command: command,
                            option: option, control: false, shift: shift, typing: typing)
    }

    func testTheKeys() {
        XCTAssertEqual(key(36, "\r", command: true, typing: true), .main)
        XCTAssertNil(key(36, "\r", typing: true), "Return is the field's")
        XCTAssertEqual(key(14, "e", command: true), .edit)
        XCTAssertEqual(key(1, "s", command: true, typing: true), .save)
        XCTAssertNil(key(1, "s", command: true, shift: true))
        XCTAssertEqual(key(36, "\r", command: true, shift: true, typing: true), .sendNotes)
        XCTAssertEqual(key(36, "\r", option: true), .jump)
        XCTAssertNil(key(36, "\r", option: true, typing: true), "a new line in the field")
        XCTAssertEqual(key(51, command: true), .remove)
        XCTAssertNil(key(51, command: true, typing: true), "the field's own delete")
        XCTAssertEqual(key(53), .escape)
    }

    func testEditAndSaveAreDeadOutsideACardsWindow() {
        XCTAssertEqual(WindowCommands.table.filter { $0.command == .save }.count, 1)
        XCTAssertEqual(WindowCommands.table.filter { $0.command == .editCard }.count, 1)
        XCTAssertEqual(WindowCommands.cardKeys, [.editCard, .save])
    }
}
