import Foundation

/// What Magpie's one field will do with what is typed. Foundation only, so the
/// host test and `MagpieEntryTests` run it without a view. A question spends
/// Claude usage, so the field says which of the two it will do before Send.
enum MagpieEntry {
    enum Kind: Equatable {
        case nothing
        /// A whole web link: sent for Magpie to read.
        case link
        /// One word that looks like a link with its `http` missing: not sent.
        case nearlyLink
        case question
    }

    static let cap = 2000
    static let linkLine = "Magpie reads this link"
    static let questionLine = "Magpie answers from your notes. This uses Claude."
    static let nearlyLine = "This looks like a link. Start it with https:// to send it."
    /// The Mac's own words for a second question (`magpie_bridge.BUSY_DETAIL`).
    static let busyLine = "Magpie is still answering the last question."
    static let tooLongLine = "Too long to send: 2,000 characters at most."
    static let noLinkLine = "The clipboard has no web link."

    /// The line over the field once an answer may have arrived: the busy
    /// words go when nothing is running.
    static func keptNote(_ note: String, running: Bool) -> String {
        !running && note == busyLine ? "" : note
    }

    /// What *Paste link* puts in the field: a web link, into an empty field
    /// only, so nothing typed is lost.
    static func pasted(_ clipboard: String?, into field: String) -> String? {
        guard trimmed(field).isEmpty, let clipboard, isWebLink(clipboard) else { return nil }
        return trimmed(clipboard)
    }

    static func trimmed(_ text: String) -> String {
        text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Whether `text` is a link the Mac will take (http or https with a host).
    static func isWebLink(_ text: String) -> Bool {
        let t = trimmed(text)
        guard !t.isEmpty, t.count <= 2048,
              t.rangeOfCharacter(from: .whitespacesAndNewlines) == nil,
              let url = URL(string: t), let scheme = url.scheme?.lowercased(),
              scheme == "http" || scheme == "https",
              let host = url.host, !host.isEmpty else { return false }
        return true
    }

    static func kind(_ text: String) -> Kind {
        let t = trimmed(text)
        if t.isEmpty { return .nothing }
        if isWebLink(t) { return .link }
        guard t.rangeOfCharacter(from: .whitespacesAndNewlines) == nil else {
            return .question
        }
        // A broken `http…` word is a link somebody mistyped, not a question.
        if t.lowercased().hasPrefix("http") { return .nearlyLink }
        let dotted = t.range(of: #"[^.\s]\.[^.\s]"#, options: .regularExpression) != nil
        return dotted ? .nearlyLink : .question
    }

    /// The line over the field for what is typed: what Send will do, or why it
    /// does nothing.
    static func line(for text: String) -> String {
        tooLong(text) ? tooLongLine : line(kind(text))
    }

    /// The page a sent link opens: a web link's, never another scheme's.
    static func page(_ link: String) -> URL? {
        isWebLink(link) ? URL(string: trimmed(link)) : nil
    }

    static func line(_ kind: Kind) -> String {
        switch kind {
        case .nothing: return ""
        case .link: return linkLine
        case .nearlyLink: return nearlyLine
        case .question: return questionLine
        }
    }

    /// The send button's spoken name.
    static func verb(_ kind: Kind) -> String {
        switch kind {
        case .link: return "Send the link"
        case .question: return "Ask"
        default: return "Send"
        }
    }

    /// The cap is the question's; a link has its own, in `isWebLink`.
    static func tooLong(_ text: String) -> Bool {
        text.count > cap && !isWebLink(text)
    }

    /// The count once a question is near the end, else empty.
    static func counter(_ text: String) -> String {
        text.count > cap - 200 && !isWebLink(text) ? "\(text.count) / \(cap)" : ""
    }

    /// The one recent link whose title is exactly the source's; nil when none
    /// or more than one address has it. The same address listed twice is one.
    static func match(source title: String,
                      recent: [(title: String, url: String)]) -> String? {
        guard !title.isEmpty else { return nil }
        let urls = Set(recent.filter { $0.title == title && isWebLink($0.url) }.map(\.url))
        return urls.count == 1 ? urls.first : nil
    }
}
