import AppKit
import XCTest
@testable import BobPanel

final class WindowCommandTests: XCTestCase {
    private func press(_ code: UInt16, _ chars: String, command: Bool = false,
                       option: Bool = false, control: Bool = false, shift: Bool = false,
                       terminal: Bool = false) -> WindowCommand? {
        WindowCommands.command(keyCode: code, characters: chars, command: command,
                               option: option, control: control, shift: shift,
                               terminal: terminal)
    }

    func testEveryViewHasItsKey() {
        for place in WindowPlace.views {
            let n = place.number!
            XCTAssertEqual(press(WindowKey.digitCodes[n]!, "\(n)", command: true), .go(place))
            XCTAssertEqual(press(WindowKey.digitCodes[n]!, "\(n)", command: true,
                                 terminal: true), .go(place), "from a terminal")
        }
        XCTAssertEqual(press(WindowKey.digitCodes[2]!, "2", control: true), .project(2))
    }

    func testNoTwoCommandsShareAChord() {
        var seen: [String: WindowCommand] = [:]
        for row in WindowCommands.table {
            for key in row.keys {
                XCTAssertNil(seen[key.glyph], "\(key.glyph): \(row.title)")
                seen[key.glyph] = row.command
            }
        }
    }

    func testEveryCommandIsCountedByAWord() {
        for row in WindowCommands.table {
            XCTAssertNotNil(PanelUsageRules.identifier(row.analytics), row.title)
        }
    }

    /// ⇧⌘K and ⇧⌘F open the two windows; ⌘K and ⌘F keep their own.
    @MainActor
    func testTheChecksAndTheFlagsHaveAKeyEach() {
        XCTAssertEqual(press(40, "K", command: true, shift: true), .manualChecks)
        XCTAssertEqual(press(3, "F", command: true, shift: true), .flags)
        XCTAssertEqual(press(40, "k", command: true), .find)
        XCTAssertEqual(press(3, "f", command: true), .searchView)
        XCTAssertEqual(WindowCommands.glyph(.manualChecks), "⇧⌘K")
        XCTAssertEqual(WindowCommands.glyph(.flags), "⇧⌘F")
        let menu = NSMenu()
        WindowMenus(nav: WindowNav(), keys: KeyRouter(), window: { nil }, show: {})
            .addAppItems(to: menu)
        XCTAssertTrue(menu.items.map(\.title).contains("Manual Checks"))
        XCTAssertEqual(ChecksRules.root(["/a"], chosen: ["a"]), "/a")
        XCTAssertEqual(ChecksRules.root(["/a", "/b"], chosen: ["a", "b"]), "")
        XCTAssertEqual(ChecksRules.root(["/a"], chosen: []), "")
    }

    func testAHostedTerminalKeepsItsControlKeys() {
        XCTAssertNil(press(WindowKey.digitCodes[1]!, "1", control: true, terminal: true))
        XCTAssertEqual(press(40, "k", command: true, terminal: true), .find)
        XCTAssertEqual(TerminalKeys.verdict(keyCode: 40, flags: [.command], characters: "k"),
                       .triage(.window(.find)))
        XCTAssertEqual(TerminalKeys.verdict(keyCode: 51, flags: [.command], characters: ""),
                       .type([0x15]))
        XCTAssertEqual(TerminalKeys.verdict(keyCode: 8, flags: [.command], characters: "c"),
                       .app(.copy))
    }

    func testTheSheetHasSevenGroups() {
        XCTAssertEqual(TriageLegend.groups.map(\.title),
                       ["Places", "Projects", "Agents", "Going", "Window",
                        "On the chosen card", "On the selected agent"])
        XCTAssertFalse(TriageLegend.line.contains("⌘P"))
    }

    func testAGreyedCommandSaysSo() {
        let state = WindowCommandState()
        XCTAssertFalse(state.enabled(.back))
        XCTAssertFalse(state.enabled(.newestMessage))
        XCTAssertTrue(WindowCommandState(newestMessage: true).enabled(.newestMessage))
        XCTAssertEqual(WindowCommands.glyph(.newestMessage), "⌘↓")
        XCTAssertFalse(state.enabled(.needsList))
        XCTAssertFalse(state.enabled(.project(1)))
        XCTAssertTrue(state.enabled(.go(.board)))
    }

    /// Settings has its own Command 1: the monitor hands its window every
    /// key before the window's table is read, and the menu gives the key up
    /// while another window has it.
    @MainActor
    func testCommandOneInSettingsStillPicksASection() throws {
        XCTAssertEqual(SettingsSectionID.allCases.first?.keyDigit, 1)
        let source = try String(contentsOfFile: #filePath.replacingOccurrences(
            of: "Tests/BobPanelTests/WindowCommandTests.swift",
            with: "Sources/BobPanel/KeyMonitor.swift"), encoding: .utf8)
        let guardAt = try XCTUnwrap(source.range(of: "self.settingsWindow?.isKey == true"))
        let table = try XCTUnwrap(source.range(of: "WindowCommands.command("))
        XCTAssertLessThan(guardAt.lowerBound, table.lowerBound)

        _ = NSApplication.shared
        let main = offscreen(), settings = offscreen()
        let keys = KeyRouter()
        let menus = WindowMenus(nav: WindowNav(), keys: keys,
                                window: { main }, show: {})
        menus.keyWindow = { settings }
        let view = menus.viewMenu()
        menus.refresh()
        XCTAssertFalse(view.performKeyEquivalent(with: try commandKey("1", 18)))
        XCTAssertNil(keys.event)
        XCTAssertTrue(view.items.allSatisfy { $0.keyEquivalent.isEmpty })
    }

    /// ⇧⌘W is the tab's close; it is greyed with nothing to close.
    func testCloseTerminalHasItsOwnChordAndGreys() {
        XCTAssertEqual(press(13, "w", command: true, shift: true), .closeTerminal)
        XCTAssertEqual(press(13, "w", command: true, shift: true, terminal: true), .closeTerminal)
        XCTAssertEqual(WindowCommands.glyph(.closeTerminal), "\u{21E7}\u{2318}W")
        var state = WindowCommandState()
        XCTAssertFalse(state.enabled(.closeTerminal))
        state.closableTab = true
        XCTAssertTrue(state.enabled(.closeTerminal))
    }

    /// ⌘W asks about the tab with the caret in a closable terminal, closes the
    /// window otherwise (Settings' too), and does nothing over a question.
    @MainActor
    func testCommandWDecidesBetweenTheTabAndTheWindow() throws {
        _ = NSApplication.shared
        let main = ClosingWindow(), settings = ClosingWindow()
        let nav = WindowNav()
        let keys = KeyRouter()
        let menus = WindowMenus(nav: nav, keys: keys, window: { main }, show: {})
        var key: NSWindow = main
        menus.keyWindow = { key }
        let file = menus.fileMenu()
        func commandW() throws {
            XCTAssertTrue(file.performKeyEquivalent(with: try commandKey("w", 13)))
        }

        try commandW()
        XCTAssertEqual(main.closes, 1, "no terminal holds the caret")
        nav.commandState.closableTab = true
        try commandW()
        XCTAssertEqual(main.closes, 2, "the caret is elsewhere")

        keys.terminalFocused = true
        try commandW()
        XCTAssertEqual(main.closes, 2)
        XCTAssertEqual(keys.event?.intent, .window(.closeTerminal))

        let sent = keys.event?.seq
        keys.tabQuestionOpen = true
        try commandW()
        try commandW()
        XCTAssertEqual(main.closes, 2)
        XCTAssertEqual(keys.event?.seq, sent, "a held ⌘W answers and doubles nothing")
        key = settings
        try commandW()
        XCTAssertEqual(settings.closes, 1, "another window closes under an open question")
        key = main

        keys.tabQuestionOpen = false
        XCTAssertTrue(file.performKeyEquivalent(with: try XCTUnwrap(NSEvent.keyEvent(
            with: .keyDown, location: .zero, modifierFlags: [.command, .shift],
            timestamp: 0, windowNumber: 0, context: nil, characters: "W",
            charactersIgnoringModifiers: "W", isARepeat: false, keyCode: 13))))
        XCTAssertEqual(keys.event?.intent, .window(.closeTerminal), "⇧⌘W is the tab's")
        XCTAssertNotEqual(keys.event?.seq, sent)
        XCTAssertEqual(main.closes, 2)
        key = settings
        try commandW()
        XCTAssertEqual(settings.closes, 2)
        XCTAssertEqual(main.closes, 2)
    }

    /// A greyed item keeps no key, so the press reaches whoever owns it.
    @MainActor
    func testAGreyedMenuItemDoesNotEatItsKey() throws {
        _ = NSApplication.shared
        let main = offscreen()
        let nav = WindowNav()
        let keys = KeyRouter()
        let menus = WindowMenus(nav: nav, keys: keys, window: { main }, show: {})
        menus.keyWindow = { main }
        let go = menus.goMenu()
        let back = try XCTUnwrap(go.items.first)
        menus.refresh()
        XCTAssertEqual(back.keyEquivalent, "")
        XCTAssertFalse(go.performKeyEquivalent(with: try commandKey("[", 33)))
        XCTAssertNil(keys.event)
        nav.commandState = WindowCommandState(needs: 0, canBack: true, canForward: false,
                                              projects: [], canNewTerminal: false)
        menus.refresh()
        XCTAssertEqual(back.keyEquivalent, "[")
    }

    func testControlOneInATerminalReachesIt() {
        XCTAssertNil(press(WindowKey.digitCodes[1]!, "1", control: true, terminal: true))
        let verdict = TerminalKeys.verdict(keyCode: WindowKey.digitCodes[1]!,
                                           flags: [.control], characters: "1")
        XCTAssertEqual(verdict, .swiftTerm)
    }

    @MainActor
    private func offscreen() -> NSWindow {
        let window = NSWindow(contentRect: NSRect(x: -20_000, y: -20_000, width: 100, height: 100),
                              styleMask: [.titled], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        return window
    }

    private func commandKey(_ characters: String, _ code: UInt16) throws -> NSEvent {
        try XCTUnwrap(NSEvent.keyEvent(
            with: .keyDown, location: .zero, modifierFlags: [.command],
            timestamp: 0, windowNumber: 0, context: nil, characters: characters,
            charactersIgnoringModifiers: characters, isARepeat: false, keyCode: code))
    }
}

private final class ClosingWindow: NSWindow {
    var closes = 0

    init() {
        super.init(contentRect: NSRect(x: -20_000, y: -20_000, width: 100, height: 100),
                   styleMask: [.titled, .closable], backing: .buffered, defer: false)
        isReleasedWhenClosed = false
    }

    override func performClose(_ sender: Any?) { closes += 1 }
}
