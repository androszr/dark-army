import Foundation

// The new idea's rules: the title and instructions a bare thought is sent as,
// the bar's buttons, the one status line and whether a planned idea has
// landed. Foundation only, so `test_phone_new_idea.py` runs it under swiftc.

/// The pages of the new idea's sheet.
enum IdeaPage: String, Hashable { case idea, written, assistant, pictures, details }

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

enum IdeaVerb { case save, writeUp, planNow }

enum IdeaBusy: Equatable { case writing, saving, sendingPictures, keepingPictures }

struct IdeaFacts: Equatable {
    var hasWords = false
    var hasTool = false
    var hasProject = false
    /// The Mac is out of reach.
    var offline = false
    /// Answering from away.
    var away = false
    var phoneCanWrite = false
    var writeUpOffered = false
    var launcherOn = false
    var scout = false
    var pictureOnPhone = false
    var busy: IdeaBusy?

    /// Somebody can write the card up now.
    var canWriteUp: Bool {
        writeUpOffered && hasProject && (!offline || phoneCanWrite)
    }

    /// Planning can start on the Mac from this page.
    var canPlanNow: Bool {
        !offline && launcherOn && hasProject && !scout && !pictureOnPhone
    }
}

struct IdeaBarFace: Equatable {
    var main: IdeaVerb?
    var second: IdeaVerb?
    var enabled: Bool
}

struct IdeaStatus: Equatable {
    var text: String
    var warning = false
    /// Offers **Add a key** beside the words.
    var addKey = false
}

enum IdeaBarRule {
    static let writingWord = "Writing it up\u{2026}"
    static let savingWord = "Saving\u{2026}"
    static let sendingPictures = "photos are still sending\u{2026}"
    static let keepingPictures = "photos are being saved on this phone\u{2026}"
    static let writingAway = "Writing from away. This can take two minutes."
    static let savedHere = "Saved here, sent when your Mac is back"
    static let waitingForProjects = "Waiting for your Mac's list of projects"
    static let needsMac = "Planning needs your Mac. Save keeps your idea."
    static let needsThought = "Write the idea first, then plan it."
    static let waitingForMac = "Waiting for your Mac"

    /// The queue's word for a press still out, as this page says it. "SENT"
    /// there means a copy left and nothing answered, which is not the Mac
    /// having the idea.
    static func waitingWord(_ mark: String) -> String {
        mark == "SENT" || mark == "NO ANSWER" ? waitingForMac : mark
    }

    static func face(_ page: IdeaPage, _ facts: IdeaFacts) -> IdeaBarFace {
        let enabled = facts.hasWords && facts.hasTool && facts.busy == nil
        func made(_ main: IdeaVerb, _ second: IdeaVerb?) -> IdeaBarFace {
            IdeaBarFace(main: main, second: second, enabled: enabled)
        }
        guard page == .idea else {
            return facts.canPlanNow ? made(.planNow, .save) : made(.save, nil)
        }
        if facts.canWriteUp { return made(.writeUp, .save) }
        if facts.writeUpOffered { return made(.save, .writeUp) }
        if facts.canPlanNow { return made(.planNow, .save) }
        return made(.save, nil)
    }

    static func label(_ verb: IdeaVerb, page: IdeaPage, face: IdeaBarFace) -> String {
        switch verb {
        case .writeUp: return "Plan it"
        case .planNow: return page == .idea ? "Plan it" : "Plan it now"
        case .save:
            return page != .idea && face.main == .planNow ? "Save for later" : "Save"
        }
    }

    /// The one status line: the first that is true.
    static func status(_ page: IdeaPage, _ facts: IdeaFacts, note: String)
        -> IdeaStatus? {
        if !note.isEmpty {
            return IdeaStatus(text: note, warning: true, addKey: note == needsMac)
        }
        switch facts.busy {
        case .sendingPictures: return IdeaStatus(text: sendingPictures)
        case .keepingPictures: return IdeaStatus(text: keepingPictures)
        case .writing where !facts.offline && facts.away:
            return IdeaStatus(text: writingAway)
        default: break
        }
        if facts.offline { return IdeaStatus(text: savedHere) }
        if !facts.hasProject { return IdeaStatus(text: waitingForProjects) }
        return nil
    }
}

/// The newest `board_create` press of one idea, as far as this rule needs it.
struct IdeaPress: Equatable {
    /// `Receipt.State`'s raw value.
    var state: String
    /// The queue's own word for it.
    var word: String
    var error: String
}

/// Where a planned idea is, from its newest receipt and the Board's cards.
enum IdeaLanding: Equatable {
    case none, held, waiting(String), landed, refused(String)

    static func of(held: Bool, press: IdeaPress?, onBoard: Bool) -> IdeaLanding {
        if onBoard { return .landed }
        // A new press drops the old words.
        if held { return .held }
        guard let press else { return .none }
        switch press.state {
        case "accepted", "done": return .landed
        case "stuck", "refused": return .refused(press.error)
        default: return .waiting(IdeaBarRule.waitingWord(press.word))
        }
    }

    /// The page takes no typing while the press is out.
    var locksThePage: Bool {
        switch self {
        case .held, .waiting, .landed: return true
        case .none, .refused: return false
        }
    }
}

/// The short word above the tab bar once the sheet has closed.
enum IdeaNote: Equatable {
    case kept, saved, savedHere

    var words: String {
        switch self {
        case .kept: return "Draft kept"
        case .saved: return "Idea saved"
        case .savedHere: return IdeaBarRule.savedHere
        }
    }
}
