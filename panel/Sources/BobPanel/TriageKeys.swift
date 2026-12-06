import Foundation

// The triage letters, once. The key monitor (`KeyMonitor.swift`) looks a
// typed character up here, and the grouped shortcut sheet the **?** button
// opens is composed from the same list, so a key the sheet names is a key
// the monitor performs and the two cannot disagree. Foundation only: the
// table is run under `swiftc` by `host/tests/test_panel_keyboard_reach.py`.
// The words come from `Verbs`, the word list the phone shares.

/// The letters the monitor performs by character, and the arrows and
/// chords it reads by key code, named for the legend.
enum TriageKeys {
    /// Every key the monitor matches by its character, lowercased, with the
    /// intent it sends and the word the legend prints beside it.
    static let table: [(key: String, intent: TriageIntent, word: String)] = [
        (key: " ", intent: .open, word: "unfold"),
        (key: "d", intent: .dismiss, word: Verbs.dismiss.label.lowercased()),
        (key: "s", intent: .stop, word: Verbs.stop.label.lowercased()),
        (key: "r", intent: .retire, word: Verbs.delete.label.lowercased()),
        (key: "w", intent: .wrapUp, word: Verbs.closeTerminal.label.lowercased()),
        (key: "/", intent: .focusFilter, word: "filter"),
        (key: "?", intent: .toggleKeys, word: "keys"),
    ]

    /// Keys the monitor reads by key code rather than by character. Listed
    /// so the legend names them too; the monitor's own `switch` performs
    /// them.
    static let leading: [(glyph: String, word: String)] = [
        (glyph: "↑↓", word: "select"),
        (glyph: "⏎", word: "jump"),
    ]
    static let trailing: [(glyph: String, word: String)] = [
        (glyph: "⌃⇥", word: "rail tabs"),
        (glyph: "⎋", word: "back"),
    ]

    /// The agent detail's three tabs, by key code: 18, 19 and 20 are the 1, 2 and 3
    /// keys wherever the layout puts the digits (some need Shift, and
    /// `charactersIgnoringModifiers` keeps Shift). The words are the tab
    /// bar's own (`DetailTabBar.label`), lowercased; a Swift test holds the
    /// two lists together, since this file may not name the view.
    static let detailChords: [(keyCode: UInt16, intent: TriageIntent, glyph: String, word: String)] = [
        (keyCode: 18, intent: .showSummary, glyph: "⌥⌘1", word: "summary"),
        (keyCode: 19, intent: .showCard, glyph: "⌥⌘2", word: "card"),
        (keyCode: 20, intent: .showTerminal, glyph: "⌥⌘3", word: "terminal"),
    ]

    /// The tab a press shows, or nil where it is not one of the two chords.
    /// ⌘ and ⌥ down, ⌃ and ⇧ up: ⌘1 / ⌘2 are the project rail's, ⌥ alone
    /// composes a character, and ⌃ digits reach a pty as control bytes.
    static func detailChord(keyCode: UInt16, command: Bool, option: Bool,
                            control: Bool, shift: Bool) -> TriageIntent? {
        guard command, option, !control, !shift else { return nil }
        return detailChords.first { $0.keyCode == keyCode }?.intent
    }

    /// The window's own chords, by key code: 40 is K and 29 is 0 wherever
    /// the layout puts them. ⌘K opens the command palette and ⌥⌘0 hides or
    /// shows the fleet rail (UI audit B4, 6 Dec 2026). **Never ⌘J**: the
    /// jump list is its own card. With the caret in a hosted terminal ⌘K
    /// stays the terminal's clear (`TerminalKeys`), and ⌥⌘0 still reaches
    /// the rail.
    static let windowChords: [(keyCode: UInt16, option: Bool, intent: TriageIntent,
                               glyph: String, word: String)] = [
        (keyCode: 40, option: false, intent: .openPalette, glyph: "⌘K", word: "commands"),
        (keyCode: 29, option: true, intent: .toggleFleetRail, glyph: "⌥⌘0", word: "fleet rail"),
    ]

    /// The window chord a press is, or nil. ⌘ down, ⌃ and ⇧ up, and ⌥
    /// exactly as the row asks: ⌘K is not ⌥⌘K, ⌥⌘0 is not ⌘0.
    static func windowChord(keyCode: UInt16, command: Bool, option: Bool,
                            control: Bool, shift: Bool) -> TriageIntent? {
        guard command, !control, !shift else { return nil }
        return windowChords.first { $0.keyCode == keyCode && $0.option == option }?.intent
    }

    /// The board's keys, performed where they are drawn (the project
    /// rail's `.keyboardShortcut`s and a focused tile), listed here so the
    /// sheet names them.
    static let board: [(glyph: String, word: String)] = [
        (glyph: "⌘1–⌘9", word: "one project"),
        (glyph: "⌘P", word: "more projects"),
        (glyph: "⇥", word: "next control"),
        (glyph: "⏎", word: "open focused card"),
    ]

    /// The window's keys the app menu performs, named for the sheet.
    static let window: [(glyph: String, word: String)] = [
        (glyph: "⌘,", word: "settings"),
        (glyph: "⌘W", word: "close window"),
    ]

    /// The intent a typed character sends, or nil where it is not a triage
    /// key — nil is the monitor handing the press back to AppKit.
    static func intent(for character: String) -> TriageIntent? {
        table.first { $0.key == character }?.intent
    }

    /// Return, keypad Enter and Space, the keys that press a focused control.
    static let pressKeyCodes: Set<UInt16> = [36, 76]
    static let pressCharacter = " "

    /// Whether this press belongs to the control holding the keyboard focus
    /// rather than to triage. With Full Keyboard Access a person Tabs onto a
    /// button, an inbox entry or a card tile; Return and Space must then
    /// press *that*, not jump or unfold the selected row. Every other key —
    /// the arrows, the letters — stays triage, and with nothing focused
    /// Return and Space are triage exactly as before. The monitor performs
    /// this answer and decides nothing (`TerminalKeys.verdict`'s shape).
    static func handsToControl(keyCode: UInt16, characters: String?,
                               controlFocused: Bool) -> Bool {
        guard controlFocused else { return false }
        return pressKeyCodes.contains(keyCode) || characters == pressCharacter
    }

    /// The arrows, which move the triage selection.
    static let selectionKeyCodes: Set<UInt16> = [123, 124, 125, 126]

    /// Whether this press moves the selection and so must end the focused
    /// control's claim first. The selection and the keyboard focus are never
    /// two cursors: after an arrow, Return and Space act on the row the
    /// arrow chose, never on a control focused before it — which might be a
    /// verb on the board nobody can see.
    static func endsControlFocus(keyCode: UInt16) -> Bool {
        selectionKeyCodes.contains(keyCode)
    }

    /// How a key is drawn in the legend: Space as its symbol, a letter in
    /// capitals as it sits on the keycap.
    static func glyph(for key: String) -> String {
        key == " " ? "⎵" : key.uppercased()
    }
}

/// The shortcut sheet the **?** button and the `?` key open: four groups,
/// Navigation, Agent, Board and Window, every key drawn as a keycap chip.
/// Composed from the tables above, so every key the monitor performs by
/// table is named exactly once (`test_panel_keyboard_reach.py`).
enum TriageLegend {
    struct Key: Equatable {
        let glyph: String
        let word: String
    }

    struct Group: Equatable {
        let title: String
        let keys: [Key]
    }

    static let titles = ["Navigation", "Agent", "Board", "Window"]

    /// The table rows each group takes, by intent.
    private static let navigationIntents: [TriageIntent] = [.focusFilter]
    private static let windowIntents: [TriageIntent] = [.toggleKeys]

    static var groups: [Group] {
        func rows(_ keep: (TriageIntent) -> Bool) -> [Key] {
            TriageKeys.table.filter { keep($0.intent) }
                .map { Key(glyph: TriageKeys.glyph(for: $0.key), word: $0.word) }
        }
        let navigation = TriageKeys.leading.map { Key(glyph: $0.glyph, word: $0.word) }
            + rows { navigationIntents.contains($0) }
            + TriageKeys.trailing.map { Key(glyph: $0.glyph, word: $0.word) }
        let agent = rows { !navigationIntents.contains($0) && !windowIntents.contains($0) }
            + TriageKeys.detailChords.map { Key(glyph: $0.glyph, word: $0.word) }
        let board = TriageKeys.board.map { Key(glyph: $0.glyph, word: $0.word) }
        let window = TriageKeys.windowChords.map { Key(glyph: $0.glyph, word: $0.word) }
            + rows { windowIntents.contains($0) }
            + TriageKeys.window.map { Key(glyph: $0.glyph, word: $0.word) }
        return zip(titles, [navigation, agent, board, window])
            .map { Group(title: $0.0, keys: $0.1) }
    }

    /// The whole sheet as one line, for VoiceOver and for the tests.
    static var line: String {
        groups.flatMap(\.keys).map { "\($0.glyph) \($0.word)" }.joined(separator: " · ")
    }
}
