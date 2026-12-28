import Foundation

// Another pass: reopening a finished card asks what should change. Every word
// and rule both clients share. `ios/BobPhone/AnotherPass.swift` holds a
// byte-equal copy from the enum's first line down
// (`host/tests/test_change_request.py`); the daemon's half is
// `card_change_request.py`.

enum AnotherPass {
    static let title = "What should change?"
    static let example = "For example: \"Make the empty state one line and move the button under it\", not \"improve it\"."
    static let waitingHeading = "The next run will be asked to change"
    static let maxChars = 3900

    /// What has been typed, and the stored words it was typed over.
    struct Draft: Equatable {
        var text: String
        var over: String
    }

    /// What the box opens with: the draft, unless the card's stored words
    /// have changed since it was typed, when the newer words win.
    static func prefill(draft: Draft?, stored: String) -> String {
        if let draft, draft.over == stored { return draft.text }
        return stored
    }

    /// An open box's draft once the card's stored words move. Nil when they
    /// are what was typed, so the edit landed: the box closes and no draft is
    /// kept, or the next Edit would open on it. Else the newer words win.
    static func settled(draft: Draft?, stored: String, done: Bool) -> Draft? {
        if !done, let draft, stored == cleaned(draft.text) { return nil }
        return Draft(text: stored, over: stored)
    }

    /// The daemon's `clean`: CRLF to a newline, every other control character
    /// but newline to a space, outer whitespace off.
    static func cleaned(_ text: String) -> String {
        var out = String.UnicodeScalarView()
        for scalar in text.replacingOccurrences(of: "\r\n", with: "\n").unicodeScalars {
            let control = scalar.properties.generalCategory == .control
            out.append(control && scalar != "\n" ? " " : scalar)
        }
        return String(out).trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Counted in Unicode scalars, as Python's `len` counts.
    static func over(_ text: String) -> Bool {
        cleaned(text).unicodeScalars.count > maxChars
    }

    /// The words that say by how much a text is over, or nil where it fits.
    /// The Mac refuses a longer text whole, so nothing is cut here either.
    static func tooLong(_ text: String) -> String? {
        let excess = cleaned(text).unicodeScalars.count - maxChars
        guard excess > 0 else { return nil }
        let noun = excess == 1 ? "character" : "characters"
        return "\(excess) \(noun) too long. The most is \(maxChars)."
    }

    /// Only a finished card going back to be worked on asks.
    static func asks(from: String, to: String) -> Bool {
        from == "done" && (to == "prep" || to == "backlog")
    }

    /// The box's one button, by what is typed and where the card is.
    static func button(text: String, column: String) -> String {
        guard column == "done" else { return "Save" }
        return cleaned(text).isEmpty ? "Skip and reopen" : "Reopen"
    }

    /// Nothing when the words are what the card already holds, so a skip
    /// sends exactly the plain move.
    static func fields(text: String, stored: String) -> [String: String] {
        let words = cleaned(text)
        return words == stored ? [:] : ["change_request": words]
    }

    /// `board_reset`'s fields: the column, and the words when there are any.
    static func moveFields(to column: String, text: String,
                           stored: String) -> [String: String] {
        fields(text: text, stored: stored)
            .merging(["column_name": column]) { _, new in new }
    }
}
