import AppKit
import XCTest
@testable import BobPanel

/// The Library's own window, made off screen with a client that is never
/// started.
@MainActor
final class LibraryWindowTests: XCTestCase {
    private let note = NoteID(root: "/w", key: "purpose")

    override func setUp() async throws { _ = NSApplication.shared }

    private func page() async -> LibraryState {
        let state = LibraryState(source: .knowledge, presses: LibraryFixtures.presses(),
                                 isPage: false)
        await state.loadNotes(["/w"]) { LibraryFixtures.notes($0, [("purpose", "Rain.")]) }
        await state.loadRules("/w") { LibraryFixtures.rules($0, words: 2) }
        return state
    }

    private func controller(_ page: LibraryState) -> LibraryWindowController {
        LibraryWindowController(client: DaemonClient(), presses: page.presses)
    }

    func testOneWindowShowsEachKindOfThing() async throws {
        let page = await page()
        let window = controller(page)
        let plan = try XCTUnwrap(try LibraryFixtures.index([
            LibraryFixtures.row("/w/plans/a.md", title: "A plan", project: "magpie",
                                day: "2026-12-24")]).rows.first)
        var first: NSWindow?
        for (item, source) in [(LibraryItem.plan(plan), LibrarySource.plans),
                               (.report("/r"), .reports), (.note(note), .knowledge),
                               (.rules("/w"), .rules), (.link("s-1"), .magpie)] {
            window.present(item, from: page, front: false)
            XCTAssertEqual(window.state.source, source)
            XCTAssertFalse(window.window?.title.isEmpty ?? true)
            if let first { XCTAssertTrue(window.window === first) }
            first = window.window
        }
        window.forceClose()
    }

    func testTheWordsBeingEditedComeAlong() async {
        let page = await page()
        page.edit(note)
        page.drafts[note]?.answer = "Rain and wind."
        let window = controller(page)
        window.present(.note(note), from: page, front: false)
        XCTAssertEqual(window.state.editing, note)
        XCTAssertEqual(window.state.drafts[note]?.answer, "Rain and wind.")
        window.forceClose()
    }

    func testEscapeLeavesTheEditThenClosesTheWindow() async {
        let page = await page()
        let window = controller(page)
        window.present(.note(note), from: page, front: false)
        window.state.edit(note)
        XCTAssertTrue(window.take(keyCode: 53, modified: false))
        XCTAssertNil(window.state.editing)
        XCTAssertTrue(window.take(keyCode: 53, modified: false))
        XCTAssertFalse(window.isVisiblyOnScreen)
        XCTAssertFalse(window.take(keyCode: 38, modified: false), "a letter is the window's own")
    }

    func testAPressInTheWindowIsReadAgainOnThePage() async {
        let page = await page()
        let window = controller(page)
        window.present(.note(note), from: page, front: false)
        let before = page.reload
        window.state.press(.confirm, note: note, title: "purpose") { _ in
            ActionResult(ok: true, detail: "")
        }
        page.presses.flush()
        await LibraryFixtures.drain()
        XCTAssertGreaterThan(page.reload, before)
        XCTAssertEqual(page.kept[note], .confirm)
        window.forceClose()
    }

    func testOneFollowUpHasOnePressIdInBoth() async {
        let page = await page()
        let window = controller(page)
        XCTAssertEqual(page.followPressID("/r", "Warm the cache"),
                       window.state.followPressID("/r", "Warm the cache"))
    }

    func testTheWindowFollowsTheTextSize() async throws {
        let page = await page()
        let window = controller(page)
        window.present(.rules("/w"), from: page, front: false)
        let before = try XCTUnwrap(window.window?.contentMinSize.width)
        window.applyScale(125)
        XCTAssertGreaterThan(try XCTUnwrap(window.window?.contentMinSize.width), before)
        window.forceClose()
    }
}
