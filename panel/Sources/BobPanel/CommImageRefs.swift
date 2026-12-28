import Foundation

/// A picture given to a chat reads `[image-1]` in the draft, as Claude
/// Code's own prompt shows one, rather than the long path it was copied to
/// (6 Dec 2026). The path is held here, per chat (`scope`, the session id),
/// and put back in the token's place when the message is sent (`expand`), so
/// the session still receives a path it can read. Numbers count up within a
/// chat's draft and start again at 1 once the draft is sent or emptied
/// (`forget`). Kept in the panel's defaults beside the drafts
/// (`CommDrafts.defaults`), so a draft restored after a relaunch still sends
/// its pictures; a token with nothing held is sent as typed.
@MainActor
enum CommImageRefs {
    static let key = "comm.imageRefs"

    private static var cache: [String: [String: String]]?

    private static func load() -> [String: [String: String]] {
        if let cache { return cache }
        let read = CommDrafts.defaults.data(forKey: key)
            .flatMap { try? JSONDecoder().decode([String: [String: String]].self, from: $0) } ?? [:]
        cache = read
        return read
    }

    private static func store(_ all: [String: [String: String]]) {
        cache = all
        if let data = try? JSONEncoder().encode(all) {
            CommDrafts.defaults.set(data, forKey: key)
        }
    }

    static func label(_ number: Int) -> String { "[image-\(number)]" }

    /// Hold `path` (already escaped as the terminal would type it) for this
    /// chat and answer the token that stands for it in the draft.
    static func token(for path: String, scope: String) -> String {
        var all = load()
        var held = all[scope] ?? [:]
        let next = (held.keys.compactMap(Int.init).max() ?? 0) + 1
        held[String(next)] = path
        all[scope] = held
        store(all)
        return label(next)
    }

    /// `text` with every token this chat holds replaced by its path; any
    /// other text, a token typed by hand included, is left as it is.
    static func expand(_ text: String, scope: String) -> String {
        guard let held = load()[scope], !held.isEmpty, text.contains("[image-") else {
            return text
        }
        var out = text
        // Highest first, so `[image-1]` never eats the front of `[image-12]`.
        for (number, path) in held.sorted(by: { (Int($0.key) ?? 0) > (Int($1.key) ?? 0) }) {
            out = replacing(label(Int(number) ?? 0), with: path, in: out)
        }
        return out
    }

    /// Each `token` in `text` given back as `path`, with a space between it
    /// and any neighbour that is not white space: a word typed straight after
    /// a picture never becomes part of its file name.
    private static func replacing(_ token: String, with path: String, in text: String) -> String {
        var out = text
        var from = out.startIndex
        while let hit = out.range(of: token, range: from..<out.endIndex) {
            var piece = path
            if hit.lowerBound > out.startIndex, !out[out.index(before: hit.lowerBound)].isWhitespace {
                piece = " " + piece
            }
            if hit.upperBound < out.endIndex, !out[hit.upperBound].isWhitespace {
                piece += " "
            }
            let offset = out.distance(from: out.startIndex, to: hit.lowerBound) + piece.count
            out.replaceSubrange(hit, with: piece)
            from = out.index(out.startIndex, offsetBy: offset)
        }
        return out
    }

    /// The file a held picture's token stands for, with the terminal's
    /// escaping undone (`TerminalDrop.escaped`); nil when none is held.
    static func path(_ number: Int, scope: String) -> String? {
        load()[scope]?[String(number)].map(unescaped)
    }

    /// The same as it stands in a sent message.
    static func typed(_ number: Int, scope: String) -> String? {
        load()[scope]?[String(number)]
    }

    /// `typed` as the file name it spells: a quoted path loses its quotes,
    /// a backslash gives way to the character after it.
    static func unescaped(_ typed: String) -> String {
        if typed.count >= 2, typed.hasPrefix("'"), typed.hasSuffix("'") {
            return String(typed.dropFirst().dropLast())
                .replacingOccurrences(of: "'\\''", with: "'")
        }
        var out = ""
        var escaped = false
        for ch in typed {
            if escaped || ch != "\\" { out.append(ch); escaped = false } else { escaped = true }
        }
        return out
    }

    /// The draft was sent or emptied: the next picture is `[image-1]` again.
    static func forget(_ scope: String) {
        var all = load()
        guard all.removeValue(forKey: scope) != nil else { return }
        store(all)
    }

    /// Tests: forget what was read so the next read comes from `defaults`.
    static func reset() { cache = nil }
}
