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
    ]

    /// Keys the monitor reads by key code rather than by character. Listed
    /// so the legend names them too; the monitor's own `switch` performs
    /// them.
    static let leading: [(glyph: String, word: String)] = [
        (glyph: "↑↓", word: "select"),
        (glyph: "⏎", word: "jump"),
    ]
    static let trailing: [(glyph: String, word: String)] = [
        (glyph: "⎋", word: "back"),
    ]

    /// The four tabs of an agent's page, by key code: 18 to 21 are the 1 to 4
    /// keys wherever the layout puts the digits (some need Shift, and
    /// `charactersIgnoringModifiers` keeps Shift). The words are
    /// `DetailTab.title`, lowercased; a Swift test holds the two lists
    /// together, since this file may not name that type.
    static let detailChords: [(keyCode: UInt16, intent: TriageIntent, glyph: String, word: String)] = [
        (keyCode: 18, intent: .showSummary, glyph: "⌥⌘1", word: "summary"),
        (keyCode: 19, intent: .showCard, glyph: "⌥⌘2", word: "card"),
        (keyCode: 20, intent: .showChat, glyph: "⌥⌘3", word: "chat"),
        (keyCode: 21, intent: .showTerminal, glyph: "⌥⌘4", word: "terminal"),
    ]

    /// The tab a press shows, or nil where it is not one of the chords.
    /// ⌘ and ⌥ down, ⌃ and ⇧ up: ⌘1 / ⌘2 are the project rail's, ⌥ alone
    /// composes a character, and ⌃ digits reach a pty as control bytes.
    static func detailChord(keyCode: UInt16, command: Bool, option: Bool,
                            control: Bool, shift: Bool) -> TriageIntent? {
        guard command, option, !control, !shift else { return nil }
        return detailChords.first { $0.keyCode == keyCode }?.intent
    }

    /// The keys a question on an agent's page owns while it has the keyboard:
    /// 1 to 9, Return, Enter, Escape and O. The arrows and the letters stay
    /// triage, so walking the agents never stops at one that asks.
    static func askOwns(keyCode: UInt16, characters: String?) -> Bool {
        if pressKeyCodes.contains(keyCode) || keyCode == 53 { return true }
        guard let characters, characters.count == 1 else { return false }
        return "123456789oO".contains(characters)
    }

    /// A focused card's and control's own keys, listed for the sheet.
    static let controls: [(glyph: String, word: String)] = [
        (glyph: "⇥", word: "next control"),
        (glyph: "⏎", word: "open focused card"),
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

/// The ⌘/ shortcut sheet: six groups, every key a keycap chip. Composed from
/// the window's key table (`WindowCommands.table`) and the triage tables
/// above, so every key that is performed is named exactly once.
enum TriageLegend {
    struct Key: Equatable {
        let glyph: String
        let word: String
    }

    struct Group: Equatable {
        let title: String
        let keys: [Key]
    }

    static var titles: [String] {
        WindowCommands.SheetGroup.allCases.map(\.rawValue)
    }

    static var groups: [Group] {
        WindowCommands.SheetGroup.allCases.map { group in
            var keys: [Key] = []
            for row in WindowCommands.table where row.group == group {
                if case .project = row.command { continue }
                guard let key = row.keys.first else { continue }
                keys.append(Key(glyph: key.glyph, word: row.title))
            }
            if group == .going {
                keys += WindowCommands.questionKeys.map {
                    Key(glyph: $0.glyph, word: "\($0.word), while a question has the keyboard")
                }
            }
            if group == .projects {
                keys.insert(Key(glyph: "⌃1–⌃9", word: "One project"), at: 0)
            }
            if group == .card {
                keys += BoardKeys.sheet.map { Key(glyph: $0.glyph, word: $0.word) }
            }
            if group == .selected {
                keys += TriageKeys.leading.map { Key(glyph: $0.glyph, word: $0.word) }
                keys += TriageKeys.table.map {
                    Key(glyph: TriageKeys.glyph(for: $0.key), word: $0.word)
                }
                keys += TriageKeys.detailChords.map { Key(glyph: $0.glyph, word: $0.word) }
                keys += TriageKeys.controls.map { Key(glyph: $0.glyph, word: $0.word) }
                keys += TriageKeys.trailing.map { Key(glyph: $0.glyph, word: $0.word) }
            }
            return Group(title: group.rawValue, keys: keys)
        }
    }

    /// The groups holding only the keys whose glyph or word has every typed
    /// word; all of them for an empty search.
    static func matching(_ query: String) -> [Group] {
        let words = query.lowercased().split(separator: " ").map(String.init)
        guard !words.isEmpty else { return groups }
        return groups.compactMap { group in
            let keys = group.keys.filter { key in
                let hay = "\(key.glyph) \(key.word)".lowercased()
                return words.allSatisfy { hay.contains($0) }
            }
            return keys.isEmpty ? nil : Group(title: group.title, keys: keys)
        }
    }

    /// The whole sheet as one line, for VoiceOver and for the tests.
    static var line: String {
        groups.flatMap(\.keys).map { "\($0.glyph) \($0.word)" }.joined(separator: " · ")
    }
}
