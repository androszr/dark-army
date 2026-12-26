import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// What the frame does with a press, on the mounted view with a client that
/// was never started: Escape, Back, the opening rule, ⌘F, a refused open.
@MainActor
final class WindowFlowTests: XCTestCase {
    private var client: DaemonClient!
    private var keys: KeyRouter!
    private var focus: FocusRouter!
    private var nav: WindowNav!
    private var window: DemoWindow!
    private var chosen = ""

    override func setUp() async throws {
        _ = NSApplication.shared
        chosen = MissionTabChoice.shared.selected
        MissionTabChoice.shared.selected = ""
    }

    override func tearDown() async throws {
        window?.close()
        window = nil
        MissionTabChoice.shared.selected = chosen
        DemoWindow.stopAccessibility()
    }

    private func mount(width: CGFloat = 1_280, height: CGFloat = 800) throws {
        client = try crowdedClient()
        client.snapshot.mission.tabs = [
            MissionTab(id: "chief", alive: true, chief: true),
            MissionTab(id: "support", alive: true, support: true),
        ]
        keys = KeyRouter()
        focus = FocusRouter()
        nav = WindowNav()
        nav.go(.board)
        let client = client!, keys = keys!, focus = focus!, nav = nav!
        window = DemoWindow(size: NSSize(width: width, height: height)) {
            PanelView(client: client, keys: keys, focus: focus, board: BoardState(), nav: nav)
        }
        window.settle(0.4)
    }

    private func press(_ intent: TriageIntent) {
        keys.send(intent)
        window.settle(0.3)
    }

    private var openAgentId: String { client.snapshot.agents.running.first?.sessionId ?? "" }

    private func openAgent() {
        nav.openAgent(client.snapshot.agents.running[0].id)
        window.settle(0.3)
    }

    func testEscapeTwiceNeverOpensTheClosedAgentAgain() throws {
        try mount()
        openAgent()
        press(.deselect)
        XCTAssertEqual(nav.spot, WindowSpot(.board))
        for _ in 0..<3 {
            press(.leavePlace)
            XCTAssertNil(nav.spot.agent)
        }
        // …and Escape settles: it does not swing between two places.
        let resting = nav.spot
        press(.leavePlace)
        XCTAssertEqual(nav.spot, resting)
    }

    func testBackToAnAgentThenEscapeClosesItForGood() throws {
        try mount()
        openAgent()
        press(.window(.go(.history)))
        press(.window(.back))
        XCTAssertNotNil(nav.spot.agent)
        press(.deselect)
        XCTAssertNil(nav.spot.agent)
        press(.leavePlace)
        XCTAssertNil(nav.spot.agent)
    }

    /// A real press on a sidebar row: outside a view update, where the tab
    /// choice is heard the moment it is written.
    private func clickRow(_ title: String) throws {
        let row = try XCTUnwrap(window.elements().first {
            $0.accessibilityRole?() == .button
                && ((($0.accessibilityLabel?() ?? nil) ?? "")).hasPrefix(title)
        }, title)
        _ = row.accessibilityPerformPress?()
        window.settle(0.3)
    }

    func testBackFromLeadsReturnsToTheChiefAgent() throws {
        try mount()
        try clickRow("Chief Agent")
        XCTAssertEqual(nav.spot.place, .chief)
        try clickRow("Lead Agents")
        XCTAssertEqual(nav.spot.place, .leads)
        press(.window(.back))
        XCTAssertEqual(nav.spot.place, .chief)
        XCTAssertEqual(MissionTabChoice.shared.selected, "chief")
    }

    /// Picked over Lead Agents, an agent opens where it can be drawn and one
    /// Back returns: the trail holds no step that would send Back forward again.
    func testBackFromAnAgentPickedOverLeadsReturnsToLeads() throws {
        try mount()
        try clickRow("Lead Agents")
        for hosted in [true, false] {
            client.snapshot.agents.running[0].ownTerminal = hosted
            window.settle(0.2)
            requestShowSession(openAgentId)
            window.settle(0.4)
            XCTAssertEqual(nav.spot, WindowSpot(hosted ? .terminals : .board,
                                                agent: client.snapshot.agents.running[0].id))
            press(.window(.back))
            XCTAssertEqual(nav.spot, WindowSpot(.leads))
        }
    }

    func testAMoveAskedForWhileAwayBeatsTheOpeningRule() throws {
        try mount()
        nav.noteAway()
        nav.go(.history)
        focus.noteShown()
        window.settle(0.3)
        XCTAssertEqual(nav.spot.place, .history)
        // Nobody asked: something waits, so the Dashboard.
        nav.noteSeen()
        nav.noteAway()
        focus.noteShown()
        window.settle(0.3)
        XCTAssertEqual(nav.spot.place, .dashboard)
    }

    func testCommandFOpensFindWhereTheToolbarDrawsNoSearchField() throws {
        // Docked column and full sidebar: the toolbar is compact on its own.
        try mount(width: 1_100, height: 700)
        if !nav.column.shown(.board, overlay: false) { nav.toggleColumn(overlay: false) }
        window.settle(0.3)
        XCTAssertTrue(nav.toolbarCompact)
        XCTAssertFalse(nav.sidebarFolded)
        press(.window(.searchView))
        XCTAssertTrue(CommandPaletteKeys.isOpen)
    }

    func testARefusedSupportOpenSaysSo() throws {
        try mount()
        client.snapshot.mission.tabs = []
        window.settle(0.2)
        press(.window(.go(.support)))
        window.settle(0.8)
        XCTAssertFalse((nav.agentNotes[.support] ?? "").isEmpty)
    }

    func testTheMorePickerClaimsTheKeys() throws {
        try mount()
        XCTAssertFalse(ProjectPickerKeys.isOpen)
        press(.window(.pickProject))
        XCTAssertTrue(ProjectPickerKeys.isOpen)
        window.close()
        window.settle(0.2)
        window = nil
        ProjectPickerKeys.isOpen = false
    }

    func testAFloatingColumnClosesWhenTheWindowWidens() throws {
        try mount(width: 1_000, height: 700)
        press(.window(.column))
        XCTAssertTrue(nav.column.overlayOpen)
        nav.bandsChanged(WindowLayout.bands(width: 1_280))
        XCTAssertFalse(nav.column.overlayOpen)
    }

    /// Something that holds the caret as a hosted terminal does.
    private final class Caret: NSView {
        override var acceptsFirstResponder: Bool { true }
    }

    private func takeCaret() -> Caret {
        window.window.identifier = NSUserInterfaceItemIdentifier("bob-panel")
        let caret = Caret(frame: NSRect(x: 0, y: 0, width: 4, height: 4))
        window.host.addSubview(caret)
        XCTAssertTrue(window.window.makeFirstResponder(caret))
        return caret
    }

    func testFindTakesTheCaretAndAPlainCloseGivesItBack() throws {
        try mount()
        let caret = takeCaret()
        press(.window(.find))
        XCTAssertFalse(window.window.firstResponder === caret)
        press(.window(.find))
        XCTAssertTrue(window.window.firstResponder === caret)
    }

    func testChoosingAnEntryThatMovesDoesNotGiveTheCaretBack() throws {
        try mount()
        let caret = takeCaret()
        press(.window(.find))
        CommandPaletteKeys.perform(.down)
        CommandPaletteKeys.perform(.down)
        window.settle(0.2)
        CommandPaletteKeys.perform(.choose)
        window.settle(0.4)
        XCTAssertNotEqual(nav.spot.place, .board)
        XCTAssertFalse(window.window.firstResponder === caret)
    }
}

/// The frame's rules behind the same fixes.
@MainActor
final class WindowFixRuleTests: XCTestCase {
    func testAPickedAgentOpensOnlyWhereItIsDrawn() {
        for place in WindowPlace.allCases {
            let page = RailLayout.page(for: place) != nil
            XCTAssertEqual(PanelView.placeForAgent(from: place, hosted: true),
                           place.isTerminalPlace ? .terminals : page ? .board : place)
            XCTAssertEqual(PanelView.placeForAgent(from: place, hosted: false),
                           place.isTerminalPlace || page ? .board : place)
        }
    }

    /// The move a menu press asks for is counted as the menu's, not a key's.
    func testAMenuPressIsNotCountedAsAKey() {
        let keys = KeyRouter()
        keys.send(.window(.go(.board)))
        XCTAssertEqual(PanelUsage.shared.freshStamp(), .key)
        keys.send(.window(.go(.board)), fromMenu: true)
        XCTAssertEqual(PanelUsage.shared.freshStamp(), .menu)
    }

    func testClosingAnAgentLeavesItOnNeitherStack() {
        let board = WindowSpot(.board), a = WindowSpot(.board, agent: "a")
        var trail = WindowTrail()
        trail.visit(from: board, to: a)
        trail.visit(from: a, to: WindowSpot(.history))
        trail.visit(from: WindowSpot(.history), to: a)
        trail.close(a, showing: board)
        XCTAssertFalse(trail.backStack.contains(a))
        XCTAssertNotEqual(trail.backStack.last, board)
    }

    func testBeforeTheFirstPictureNothingSaysAllClearOrLive() {
        XCTAssertEqual(WindowToolbar.pill(link: .connecting, needs: 0), .connecting)
        XCTAssertEqual(LookPill(kind: .connecting, action: {}).words, "Connecting…")
        XCTAssertEqual(WindowToolbar.detail(shown: [], order: [], link: .connecting),
                       "All projects")
    }

    func testThePhoneLinkBannerSaysSinceWhen() throws {
        let client = DaemonClient()
        var snapshot = try madeUpSnapshot()
        snapshot.devices.awayOutage = try DemoShotsTests.decode(
            ["line": "The away link is down.", "since": snapshot.generatedAt - 7_200],
            as: AwayOutage.self)
        client.snapshot = snapshot
        let banner = WindowBannerRules.all(WindowBanners(client: client).facts)
            .first { $0.id == "phone_link" }
        let since = try XCTUnwrap(banner).detail
        XCTAssertTrue(since.hasPrefix("Since ") && since.contains("2h"), since)

        var facts = WindowBannerRules.Facts()
        facts.phoneLine = "The away link is down."
        facts.phoneSince = "Since 14:02 · 2h"
        XCTAssertEqual(WindowBannerRules.all(facts).first?.detail, "Since 14:02 · 2h")
        facts = WindowBannerRules.Facts()
        facts.openRefusal = "No."
        XCTAssertEqual(WindowBannerRules.all(facts).first?.title, "No.")
    }

    func testAQuitWaitsForAHeldPressToGoAndNoLonger() async throws {
        var sent = false
        LookPresses(seconds: 60) { _ in }.press(id: "x", words: "x", counts: nil) {
            LastSends.run {
                try? await Task.sleep(nanoseconds: 100_000_000)
                sent = true
            }
        }
        // Flushed, as quitting does.
        let presses = LookPresses(seconds: 60) { _ in }
        presses.press(id: "y", words: "y", counts: nil) {
            LastSends.run {
                try? await Task.sleep(nanoseconds: 100_000_000)
                sent = true
            }
        }
        presses.flush()
        XCTAssertEqual(LastSends.count, 1)
        let done = expectation(description: "settled")
        LastSends.settle { done.fulfill() }
        await fulfillment(of: [done], timeout: 2)
        XCTAssertTrue(sent)
        XCTAssertEqual(LastSends.count, 0)

        // Held open until the test lets it go, so no clock decides this.
        var release = false
        LastSends.run {
            while !release { try? await Task.sleep(nanoseconds: 10_000_000) }
        }
        let gaveUp = expectation(description: "bounded")
        LastSends.settle(within: 0.05) { gaveUp.fulfill() }
        await fulfillment(of: [gaveUp], timeout: 10)
        XCTAssertEqual(LastSends.count, 1)
        release = true
        let letGo = expectation(description: "let go")
        LastSends.settle(within: 10) { letGo.fulfill() }
        await fulfillment(of: [letGo], timeout: 20)
        XCTAssertEqual(LastSends.count, 0)
        XCTAssertLessThan(LastSends.limit, PanelExit.backstopSeconds)
    }

    func testMenuKeysAreGreyedUnderASheetAndAPressMarksARequest() throws {
        _ = NSApplication.shared
        func offscreen() -> NSWindow {
            let window = NSWindow(contentRect: NSRect(x: -20_000, y: -20_000, width: 200, height: 200),
                                  styleMask: [.titled], backing: .buffered, defer: false)
            window.isReleasedWhenClosed = false
            return window
        }
        let main = offscreen(), sheet = offscreen()
        let nav = WindowNav()
        let menus = WindowMenus(nav: nav, keys: KeyRouter(), window: { main }, show: {})
        menus.keyWindow = { main }
        let view = menus.viewMenu()
        menus.refresh()
        let first = try XCTUnwrap(view.items.first)
        XCTAssertEqual(first.keyEquivalent, "1")
        nav.noteSeen()
        nav.noteAway()
        _ = NSApp.sendAction(try XCTUnwrap(first.action), to: first.target, from: first)
        XCTAssertTrue(nav.openOnShow(needs: 1))
        main.orderBack(nil)
        main.beginSheet(sheet)
        defer { main.endSheet(sheet); main.close() }
        RunLoop.main.run(until: Date().addingTimeInterval(0.2))
        XCTAssertNotNil(main.attachedSheet)
        menus.refresh()
        XCTAssertTrue(view.items.allSatisfy { $0.keyEquivalent.isEmpty })
    }

    /// A pop-up of the main window gets its own keys: Return and Escape
    /// answer the tab's question instead of jumping to an agent, and the
    /// caret comes back where it was once it closes.
    func testAPopUpKeepsItsKeysAndGivesTheCaretBack() throws {
        _ = NSApplication.shared
        let main = NSWindow(contentRect: NSRect(x: -20_000, y: -20_000, width: 300, height: 200),
                            styleMask: [.titled], backing: .buffered, defer: false)
        main.isReleasedWhenClosed = false
        let field = NSTextField(frame: NSRect(x: 10, y: 10, width: 100, height: 22))
        main.contentView?.addSubview(field)
        main.orderBack(nil)
        main.makeFirstResponder(field)
        let caret = main.firstResponder
        let popover = NSPopover()
        popover.animates = false
        let content = NSViewController()
        content.view = NSView(frame: NSRect(x: 0, y: 0, width: 100, height: 60))
        popover.contentViewController = content
        popover.show(relativeTo: field.bounds, of: field, preferredEdge: .maxY)
        RunLoop.main.run(until: Date().addingTimeInterval(0.3))
        let popup = try XCTUnwrap(content.view.window)
        XCTAssertTrue(KeyRouter.popupKeepsKeys(popup, main: main))
        XCTAssertFalse(KeyRouter.popupKeepsKeys(main, main: main))
        XCTAssertFalse(KeyRouter.popupKeepsKeys(nil, main: main))
        popover.close()
        RunLoop.main.run(until: Date().addingTimeInterval(0.3))
        XCTAssertTrue(main.firstResponder === caret)
        main.close()
        let source = try String(contentsOfFile: #filePath.replacingOccurrences(
            of: "Tests/BobPanelTests/WindowFlowTests.swift",
            with: "Sources/BobPanel/KeyMonitor.swift"), encoding: .utf8)
        let rung = try XCTUnwrap(source.range(of: "popupKeepsKeys(event.window"))
        let terminal = try XCTUnwrap(source.range(of: "self.keys.terminalFocused ||"))
        XCTAssertLessThan(rung.lowerBound, terminal.lowerBound,
                          "above the terminal and triage rungs")
    }

    func testFullScreenPutsTheEmptyToolbarAway() {
        _ = NSApplication.shared
        let window = NSWindow(contentRect: NSRect(x: -20_000, y: -20_000, width: 200, height: 200),
                              styleMask: [.titled, .resizable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.toolbar = NSToolbar(identifier: "bob-full-screen-test")
        FullScreenToolbar.set(window, fullScreen: true)
        XCTAssertEqual(window.toolbar?.isVisible, false)
        FullScreenToolbar.set(window, fullScreen: false)
        XCTAssertEqual(window.toolbar?.isVisible, true)
    }
}
