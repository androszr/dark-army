import AppKit
import XCTest
@testable import BobPanel

/// The board's one table of keys, and that everything a card offers is
/// reached with the keyboard.
final class BoardKeysTests: XCTestCase {
    private func action(_ code: UInt16, _ characters: String? = nil, command: Bool = false,
                        option: Bool = false, shift: Bool = false, repeats: Bool = false)
    -> BoardKeys.Action? {
        BoardKeys.action(keyCode: code, characters: characters, command: command, option: option,
                         control: false, shift: shift, repeats: repeats)
    }

    func testEachKeyAnswersOnceAndOnlyMovesRepeat() {
        XCTAssertEqual(Set(BoardKeys.table.map(\.glyph)).count, BoardKeys.table.count)
        XCTAssertEqual(action(126), .move(.up))
        XCTAssertEqual(action(126, repeats: true), .move(.up))
        XCTAssertEqual(action(36), .open)
        XCTAssertNil(action(36, repeats: true))
        XCTAssertEqual(action(49), .look)
        XCTAssertEqual(action(36, option: true), .jump)
        XCTAssertEqual(action(124, command: true, option: true), .stage(forward: true))
        XCTAssertEqual(action(125, command: true, option: true), .order(up: false))
        XCTAssertEqual(action(51, command: true), .remove)
        XCTAssertNil(action(51), "a bare Delete removes nothing")
        XCTAssertEqual(action(8, "c", command: true), .copyTitle)
        XCTAssertNil(action(8, "c", command: true, shift: true))
        XCTAssertNil(action(36, command: true), "\u{2318}\u{21A9} is the window's own row")
    }

    func testNoKeyActsWhileSomethingElseHasTheKeyboard() {
        let open = BoardKeys.Context(boardShown: true)
        XCTAssertTrue(BoardKeys.takes(open))
        XCTAssertFalse(BoardKeys.takes(.init()))
        let covers: [WritableKeyPath<BoardKeys.Context, Bool>] = [
            \.agentOpen, \.field, \.terminal, \.sheet, \.question, \.popup, \.otherWindow]
        for cover in covers {
            var context = open
            context[keyPath: cover] = true
            XCTAssertFalse(BoardKeys.takes(context))
        }
    }

    func testAStageKeySkipsNothingButTheEnds() {
        let shown: [BoardColumn] = [.inProgress, .queue, .backlog, .prep, .done]
        XCTAssertEqual(BoardKeys.stage(after: .prep, forward: true, shown: shown), .backlog)
        XCTAssertNil(BoardKeys.stage(after: .prep, forward: false, shown: shown))
        XCTAssertNil(BoardKeys.stage(after: .done, forward: true, shown: shown))
    }

    /// The success criterion: a card's list and the Card menu are one list,
    /// so each entry has its key or stands in the menu under its own words.
    @MainActor
    func testEveryEntryOfACardsListIsReachedByTheKeyboard() throws {
        _ = NSApplication.shared
        let client = DaemonClient()
        client.snapshot.board.dispatchEnabled = true
        client.snapshot.board.queueColumnSupported = true
        let state = BoardState()
        for column in ["prep", "backlog", "queue", "in_progress", "done"] {
            var card = BoardCard()
            card.id = "a"
            card.title = "Made up"
            card.column = column
            card.tool = "claude"
            card.root = "/p"
            if column != "prep" { card.planPath = "/p/plans/a.md" }
            client.snapshot.board.cards = [card]
            let entries = BoardCardActions(state: state, client: client).menu(card)
            XCTAssertEqual(entries.first?.key, BoardKeys.glyph(.open), column)
            XCTAssertEqual(entries.last?.key, BoardKeys.glyph(.remove), column)
            let menu = CardMenu()
            menu.entries = { entries }
            var pressed: [BoardCardMenu.Act] = []
            menu.press = { pressed.append($0) }
            let list = try XCTUnwrap(menu.item { true }.submenu)
            menu.menuNeedsUpdate(list)
            XCTAssertEqual(list.items.map(\.title), entries.map(\.title))
            var acts: [BoardCardMenu.Act] = []
            func walk(_ entries: [BoardCardMenu.Entry], _ items: [NSMenuItem]) {
                for (entry, item) in zip(entries, items) {
                    if entry.children.isEmpty {
                        guard let act = entry.act else { continue }
                        acts.append(act)
                        _ = item.target?.perform(item.action, with: item)
                    } else {
                        walk(entry.children, item.submenu?.items ?? [])
                    }
                }
            }
            walk(entries, list.items)
            XCTAssertEqual(pressed, acts, column)
            // Closed, it holds no key.
            menu.menuDidClose(list)
            XCTAssertTrue(list.items.allSatisfy { $0.keyEquivalent.isEmpty })
        }
        let menu = CardMenu()
        let list = try XCTUnwrap(menu.item { true }.submenu)
        menu.menuNeedsUpdate(list)
        XCTAssertEqual(list.items.map(\.title), [CardMenu.none])
        XCTAssertFalse(list.items[0].isEnabled)
    }
}
