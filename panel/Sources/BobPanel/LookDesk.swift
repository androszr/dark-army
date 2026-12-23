import Foundation

// The Mac-only pure rules of the new look and the words it shares with the
// iPhone (`docs/panel-window-contract.md`, *The new look's shared parts*).
// Foundation only: no view, no clock of its own.

enum LookDesk {
    /// Whether a new-look surface opens dark: the switch wins over the Mac.
    static func opensDark(alwaysDark: Bool, systemDark: Bool) -> Bool {
        alwaysDark || systemDark
    }

    /// The option a typed digit marks, counted from zero. "1" to "9" only,
    /// and only where that option exists.
    static func mark(_ key: Character, count: Int) -> Int? {
        guard key.isASCII, let digit = key.wholeNumberValue,
              digit >= 1, digit <= count else { return nil }
        return digit - 1
    }

    /// The option Return sends: the marked one, else the recommended one,
    /// else none.
    static func toSend(marked: Int?, recommended: Int?) -> Int? {
        marked ?? recommended
    }

    /// The letter before a usage ring. Claude and Codex share a first letter,
    /// so Codex is "X" and Grok "G"; else the name's own.
    static func ringLetter(provider: String, name: String) -> String {
        switch provider {
        case "codex": return "X"
        case "grok": return "G"
        default: return String(name.prefix(1))
        }
    }

    /// ⌘Z presses Undo unless the person is typing, where it stays the
    /// field's own.
    static func undoTakesCommandZ(typing: Bool) -> Bool { !typing }

    /// The tokens left after Delete in a search field, or nil where Delete
    /// stays the text's own.
    static func tokensAfterDelete<Token>(text: String, tokens: [Token]) -> [Token]? {
        guard text.isEmpty, !tokens.isEmpty else { return nil }
        return Array(tokens.dropLast())
    }
}

/// The words of the new look. Those the iPhone says too are checked against
/// its files by `test_mac_look.py`; never reword one side alone.
enum LookWords {
    static func moreLimits(_ count: Int) -> String {
        count == 1 ? "1 more limit" : "\(count) more limits"
    }

    static let allClear = "All clear"
    static let somethingElse = "Something else…"
    static let undo = "Undo"
    static let tryAgain = "Try again"
    static let keepThem = "Keep them"

    static func needYou(_ count: Int) -> String {
        if count <= 0 { return allClear }
        return count == 1 ? "1 needs you" : "\(count) need you"
    }

    static func undoLeft(_ left: Int) -> String {
        left == 1 ? "1 second to undo" : "\(left) seconds to undo"
    }

    // The Mac's own.
    static let recommended = "Recommended"
    static let snooze = "Snooze"
    static let newTerminal = "New terminal"
    static let openLog = "Open the log"

    static func keysHint(_ count: Int) -> String {
        let last = min(count, 9)
        return last > 1 ? "1–\(last) to pick, Return send" : "1 to pick, Return send"
    }
}
