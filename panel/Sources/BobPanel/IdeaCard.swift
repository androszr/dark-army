import Foundation

// What a card is sent as when only the idea was typed: the phone's own rule,
// byte-equal with `ios/BobPhone/IdeaRules.swift` (`test_mac_board_lines.py`).

enum IdeaCard {
    /// A title made from an idea is no longer than this.
    static let titleLimit = 80
    /// The Mac's own ceilings (`board.MAX_TITLE_CHARS`,
    /// `MAX_PROMPT_CHARS`, `MAX_SUMMARY_CHARS`), counted the way Python
    /// counts: in code points.
    static let maxTitle = 200
    static let maxPrompt = 8000
    static let maxSummary = 2000

    private static func trimmed(_ text: String) -> String {
        text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Title and instructions as sent. What was typed always wins. An idea
    /// stands as the instructions where none were written, so a cut title
    /// loses nothing. Beside written instructions the thought joins them,
    /// whatever page is up, unless a write-up consumed it (`writtenFrom`, the
    /// thought as it was then) or they already hold it.
    static func words(title: String, prompt: String, idea: String,
                      writtenFrom: String)
        -> (title: String, prompt: String) {
        let thought = trimmed(idea)
        let named = trimmed(title).isEmpty ? self.title(from: idea) : title
        var body = prompt
        if trimmed(prompt).isEmpty {
            body = thought
        } else if !thought.isEmpty, thought != trimmed(writtenFrom),
                  !prompt.contains(thought) {
            body = prompt + "\n\n" + thought
        }
        return (named, body)
    }

    /// The first sentence of the first non-empty line, white space collapsed.
    /// Over `titleLimit` it is cut at a word and ends in "…".
    static func title(from idea: String) -> String {
        let line = idea.split(whereSeparator: \.isNewline)
            .map { $0.split(whereSeparator: \.isWhitespace).joined(separator: " ") }
            .first { !$0.isEmpty } ?? ""
        var out = firstSentence(line)
        if fits(out) {
            if out.hasSuffix("."), !out.hasSuffix("..") { out.removeLast() }
            return out
        }
        var cut = ""
        for word in out.split(separator: " ") {
            let next = cut.isEmpty ? String(word) : cut + " " + word
            if !fits(next + "\u{2026}") { break }
            cut = next
        }
        if cut.isEmpty {
            // One word longer than a title (a web address): cut inside it.
            for character in out {
                if !fits(cut + String(character) + "\u{2026}") { break }
                cut.append(character)
            }
        }
        while let last = cut.last, ",;:. ".contains(last) { cut.removeLast() }
        return cut + "\u{2026}"
    }

    private static func fits(_ text: String) -> Bool {
        text.count <= titleLimit && text.unicodeScalars.count <= maxTitle
    }

    private static let abbreviations: Set<String> = [
        "e.g", "i.e", "etc", "vs", "mr", "mrs", "dr", "st", "no", "approx",
        "np", "itd", "itp", "tzn", "tj", "m.in", "ul",
    ]

    /// Up to the first ".", "!" or "?" that ends a sentence: followed by a
    /// space or nothing, and for a full stop not an abbreviation and not
    /// before a small letter.
    private static func firstSentence(_ line: String) -> String {
        let characters = Array(line)
        for (index, character) in characters.enumerated()
        where ".!?".contains(character) {
            let after = index + 1
            if after < characters.count, characters[after] != " " { continue }
            if character == "." {
                let before = String(characters[..<index])
                let word = String(before.split(separator: " ").last ?? "")
                    .lowercased()
                if abbreviations.contains(word) { continue }
                if word.count == 1, word.first?.isLetter == true { continue }
                if after + 1 < characters.count, characters[after + 1].isLowercase {
                    continue
                }
            }
            return String(characters[...index])
        }
        return line
    }

    /// The store's own sentence, or nil when it will take the card. Asked
    /// before a card is banked: a waiting card can be retried, not corrected.
    static func refusal(title: String, prompt: String, summary: String) -> String? {
        let name = trimmed(title)
        if name.isEmpty { return "a card needs a title" }
        if name.unicodeScalars.count > maxTitle {
            return "title is longer than \(maxTitle) characters"
        }
        if prompt.unicodeScalars.count > maxPrompt {
            return "instructions are longer than \(maxPrompt) characters"
        }
        if trimmed(summary).unicodeScalars.count > maxSummary {
            return "the summary is longer than \(maxSummary) characters"
        }
        return nil
    }
}
