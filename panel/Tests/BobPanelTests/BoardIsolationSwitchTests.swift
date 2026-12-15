import XCTest
@testable import BobPanel

/// Card isolation on the board: the tolerant decode of a card's three
/// worktree keys and the board's `isolation_overrides`, and the one rule the
/// In progress heading's switch reads. `docs/card-worktrees.md`,
/// `plans/2026-09-28-card-worktree-isolation.md`.
final class BoardIsolationSwitchTests: XCTestCase {

    private func card(_ json: String) throws -> BoardCard {
        try JSONDecoder().decode(BoardCard.self, from: Data(json.utf8))
    }

    private func board(_ json: String) throws -> Board {
        try JSONDecoder().decode(Board.self, from: Data(json.utf8))
    }

    func testACardWithoutTheKeysDecodesEmpty() throws {
        let decoded = try card(#"{"id":"a","title":"kept","column_name":"backlog"}"#)
        XCTAssertEqual(decoded.isolation, "")
        XCTAssertEqual(decoded.worktreeBranch, "")
        XCTAssertEqual(decoded.worktreeNote, "")
        XCTAssertEqual(decoded.title, "kept")
    }

    func testACardWithTheKeysDecodesThem() throws {
        let decoded = try card(#"""
            {"id":"a","isolation":"on","worktree_branch":"card/abcd1234-fix-it",
             "worktree_path":"/p/.worktrees/card-abcd1234",
             "worktree_note":"Dark Army is preparing this card's own branch"}
            """#)
        XCTAssertEqual(decoded.isolation, "on")
        XCTAssertEqual(decoded.worktreeBranch, "card/abcd1234-fix-it")
        XCTAssertEqual(decoded.worktreeNote,
                       "Dark Army is preparing this card's own branch")
    }

    func testAMalformedKeyNeverBlanksTheCard() throws {
        let decoded = try card(#"""
            {"id":"a","title":"kept","isolation":3,"worktree_branch":null,
             "worktree_note":{}}
            """#)
        XCTAssertEqual(decoded.title, "kept")
        XCTAssertEqual(decoded.isolation, "")
        XCTAssertEqual(decoded.worktreeBranch, "")
        XCTAssertEqual(decoded.worktreeNote, "")
    }

    func testABoardWithoutOverridesDecodesToAnEmptyMap() throws {
        let decoded = try board(#"{"cards":[],"parallel_limit":2}"#)
        XCTAssertEqual(decoded.isolationOverrides, [:])
        XCTAssertEqual(decoded.parallelLimit, 2)
    }

    func testABoardCarriesItsOverrides() throws {
        let decoded = try board(#"{"cards":[],"isolation_overrides":{"/p":false}}"#)
        XCTAssertEqual(decoded.isolationOverrides, ["/p": false])
    }

    func testIsolationStateIsTheFirstCardThatSaysOne() throws {
        let none = try card(#"{"id":"a"}"#)
        let off = try card(#"{"id":"b","isolation":"off"}"#)
        let on = try card(#"{"id":"c","isolation":"on"}"#)
        XCTAssertEqual(BoardProjectControls.isolationState(cards: []), "")
        XCTAssertEqual(BoardProjectControls.isolationState(cards: [none]), "")
        XCTAssertEqual(BoardProjectControls.isolationState(cards: [none, off, on]),
                       "off")
        XCTAssertEqual(BoardProjectControls.isolationState(cards: [on, off]), "on")
    }

    // MARK: - The preparation step line (`worktree_prepare`)

    func testAbsentPrepareKeyDecodesToNothingToDraw() throws {
        let decoded = try card(#"{"id":"a","title":"kept","column_name":"backlog"}"#)
        XCTAssertNil(decoded.worktreePrepare)
        XCTAssertEqual(decoded.title, "kept")
    }

    func testRunningPrepareDecodesVerbatim() throws {
        let decoded = try card(#"""
            {"id":"a","title":"kept","worktree_prepare":{"state":"running",
             "step":2,"steps":3,"label":"copying files in",
             "line":"Preparing workspace \u2014 step 2 of 3: copying files in"}}
            """#)
        let prep = try XCTUnwrap(decoded.worktreePrepare)
        XCTAssertFalse(prep.failed)
        XCTAssertEqual(prep.step, 2)
        XCTAssertEqual(prep.steps, 3)
        XCTAssertEqual(prep.line,
                       "Preparing workspace \u{2014} step 2 of 3: copying files in")
        XCTAssertFalse(prep.retry)
    }

    func testFailedPrepareCarriesRetryAndTheTerminalChoice() throws {
        let decoded = try card(#"""
            {"id":"a","title":"kept","dispatch_error":"the script failed",
             "worktree_prepare":{"state":"failed","step":3,"steps":3,
             "label":"running the project's setup script",
             "line":"Stopped at step 3 of 3: running the project's setup script",
             "retry":true,"own_terminal":true}}
            """#)
        let prep = try XCTUnwrap(decoded.worktreePrepare)
        XCTAssertTrue(prep.failed)
        XCTAssertTrue(prep.retry)
        XCTAssertTrue(prep.ownTerminal)
        XCTAssertEqual(decoded.dispatchError, "the script failed")
    }

    func testMalformedPrepareNeverBlanksTheCard() throws {
        for bad in ["[]", "3", "null", #"{"state":7,"step":"x","line":{},"retry":"yes"}"#] {
            let decoded = try card(
                #"{"id":"a","title":"kept","worktree_prepare":"# + bad + "}")
            XCTAssertEqual(decoded.title, "kept")
            if let prep = decoded.worktreePrepare {
                XCTAssertEqual(prep.line, "")
                XCTAssertFalse(prep.retry)
            }
        }
    }

    func testPrepareStartInstantDecodes() throws {
        let decoded = try card(#"""
            {"id":"a","title":"kept","worktree_prepare":{"state":"running",
             "step":3,"steps":3,"label":"running the project's setup script",
             "line":"Preparing workspace \u2014 step 3 of 3: running the project's setup script",
             "step_started_at":1700000000}}
            """#)
        let prep = try XCTUnwrap(decoded.worktreePrepare)
        XCTAssertEqual(prep.stepStartedAt, 1_700_000_000)
        XCTAssertEqual(prep.step, 3)
    }

    func testMalformedPrepareStartInstantKeepsTheLine() throws {
        for bad in [#""soon""#, "null", "[]", "{}"] {
            let decoded = try card(
                #"{"id":"a","title":"kept","worktree_prepare":{"state":"running","step":3,"steps":3,"line":"the line","step_started_at":"# + bad + "}}")
            let prep = try XCTUnwrap(decoded.worktreePrepare)
            XCTAssertEqual(prep.stepStartedAt, 0)
            XCTAssertEqual(prep.line, "the line")
            XCTAssertEqual(prep.step, 3)
        }
        let absent = try card(
            #"{"id":"a","worktree_prepare":{"state":"running","line":"the line"}}"#)
        XCTAssertEqual(try XCTUnwrap(absent.worktreePrepare).stepStartedAt, 0)
    }
}
