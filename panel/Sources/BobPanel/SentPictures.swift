import Foundation

// Byte-pinned to `ios/BobPhone/SentPictures.swift` from `enum SentPictures {`
// down (`host/tests/test_sent_pictures.py`): edit both together.

/// A picture the person sent, found inside their own message: its path is
/// taken out of the words so the chat can draw the picture above only what
/// was typed. The one rule both apps use, and it runs on the person's
/// messages; whatever compares or sends keeps the original text.
enum SentPictures {
    /// At most this many pictures a message; a later one stays words.
    static let limit = 12
    static let extensions = ["jpeg", "png", "jpg", "gif", "webp", "heic"]
    /// Where the Mac keeps what a person attached, and the folder's old name.
    static let markers = ["/.dark-army/attachments/", "/.bob-companion/attachments/"]
    /// What `attachments.inline_line` says for a photo sent with no words.
    static let stockWords = "Look at the attached file"
    /// Stands where a path was while the words around it are tidied.
    private static let token = "\u{E000}"

    struct Split: Equatable {
        var words: String
        var pictures: [String]
    }

    /// The message's words without the paths of the pictures in it, and
    /// those pictures in the order written, each once. A text with no picture
    /// comes back untouched.
    static func split(_ text: String) -> Split {
        guard text.contains("/attachments/") else { return Split(words: text, pictures: []) }
        let chars = Array(text)
        var pictures: [String] = []
        var spans: [Range<Int>] = []
        var floor = 0
        var i = 0
        while i < chars.count {
            guard let marker = marker(at: i, in: chars), i >= floor,
                  let found = picture(around: i, marker: marker, in: chars, floor: floor)
            else { i += 1; continue }
            if pictures.contains(found.path) {
                spans.append(found.span)
            } else if pictures.count < limit {
                pictures.append(found.path)
                spans.append(found.span)
            }
            floor = found.span.upperBound
            i = found.span.upperBound
        }
        guard !spans.isEmpty else { return Split(words: text, pictures: []) }
        var marked = ""
        var last = 0
        for span in spans {
            marked += String(chars[last..<span.lowerBound]) + token
            last = span.upperBound
        }
        marked += String(chars[last...])
        return Split(words: tidy(marked), pictures: pictures)
    }

    /// What a message with pictures is read out as.
    static func spoken(pictures: Int, words: String) -> String {
        let said = pictures == 1 ? "You sent a picture" : "You sent \(pictures) pictures"
        return words.isEmpty ? said : "\(said). \(words)"
    }

    // MARK: - Finding a path

    private static func marker(at i: Int, in chars: [Character]) -> String? {
        guard chars[i] == "/" else { return nil }
        return markers.first { marker in
            var j = i
            for c in marker {
                guard j < chars.count, chars[j] == c else { return false }
                j += 1
            }
            return true
        }
    }

    private static func isNameChar(_ c: Character) -> Bool {
        c.isASCII && (c.isLetter || c.isNumber || c == "." || c == "_" || c == "-")
    }

    private static func isFolderChar(_ c: Character) -> Bool {
        c.isASCII && ((c.isLetter && c.isLowercase) || c.isNumber || c == "-")
    }

    private static func isBoundary(_ c: Character) -> Bool {
        c.isWhitespace || "\"'`()[]{}<>,;|".contains(c)
    }

    /// Whether the character at `i` follows an odd run of backslashes.
    private static func isEscaped(_ i: Int, in chars: [Character]) -> Bool {
        var count = 0
        var j = i - 1
        while j >= 0, chars[j] == "\\" { count += 1; j -= 1 }
        return count % 2 == 1
    }

    /// The whole picture path holding the marker at `m`, nil when what is
    /// there is not one. Nothing before `floor` is read.
    private static func picture(around m: Int, marker: String, in chars: [Character],
                                floor: Int) -> (path: String, span: Range<Int>)? {
        var begin = m
        while begin > floor {
            let p = begin - 1
            if isEscaped(p, in: chars) { begin = max(floor, p - 1); continue }
            if isBoundary(chars[p]) { break }
            begin = p
        }
        guard let start = pathStart(Array(chars[begin..<m])) else { return nil }
        let after = m + marker.count
        var k = after
        while k < chars.count, isFolderChar(chars[k]) { k += 1 }
        let nameStart = (k < chars.count && chars[k] == "/" && (8...40).contains(k - after))
            ? k + 1 : after
        var e = nameStart
        while e < chars.count, isNameChar(chars[e]) { e += 1 }
        guard let length = nameLength(Array(chars[nameStart..<e])) else { return nil }
        let end = nameStart + length
        // A folder that merely ends like a picture is no picture; a second
        // path glued straight on is one.
        if end < chars.count, chars[end] == "/",
           !String(chars[end..<min(chars.count, end + 7)]).hasPrefix("/Users/") {
            return nil
        }
        var path = ""
        var escaped = false
        for c in chars[(begin + start)..<end] {
            if escaped || c != "\\" { path.append(c); escaped = false } else { escaped = true }
        }
        guard !path.components(separatedBy: "/").contains("..") else { return nil }
        return (path, (begin + start)..<end)
    }

    /// Where the path begins in what runs up to the marker: a word stuck in
    /// front stays a word, and a web address is no path.
    private static func pathStart(_ prefix: [Character]) -> Int? {
        let text = String(prefix)
        if text.contains("://") || text.hasPrefix("//") { return nil }
        if prefix.first == "/" { return 0 }
        let users = Array("/Users/")
        if prefix.count >= users.count {
            for i in stride(from: prefix.count - users.count, through: 0, by: -1)
            where Array(prefix[i..<(i + users.count)]) == users {
                return i
            }
        }
        for i in stride(from: prefix.count - 1, through: 0, by: -1)
        where prefix[i] == "~" && (i == prefix.count - 1 || prefix[i + 1] == "/") {
            return i
        }
        return nil
    }

    /// How much of the run after the folder is the file name: it ends at the
    /// first picture extension, or at the last one when the run ends on one.
    private static func nameLength(_ run: [Character]) -> Int? {
        guard let first = run.first, first != "." else { return nil }
        var trimmed = run.count
        while trimmed > 0, "._-".contains(run[trimmed - 1]) { trimmed -= 1 }
        func ends(_ length: Int) -> Bool {
            let name = String(run[0..<length]).lowercased()
            return extensions.contains { name.hasSuffix("." + $0) && name.count > $0.count + 1 }
        }
        if trimmed > 0, ends(trimmed) { return trimmed }
        for p in run.indices where p > 0 && run[p] == "." {
            let rest = String(run[(p + 1)...]).lowercased()
            if let ext = extensions.first(where: { rest.hasPrefix($0) }) {
                return p + 1 + ext.count
            }
        }
        return nil
    }

    // MARK: - Tidying the words

    private static func replace(_ text: String, _ pattern: String, with template: String) -> String {
        text.replacingOccurrences(of: pattern, with: template, options: .regularExpression)
    }

    /// Takes out each token with whatever held only it, joining the words on
    /// both sides with one space and keeping the line breaks typed.
    private static func tidy(_ marked: String) -> String {
        let t = token
        var out = marked
        var before = ""
        while before != out {
            before = out
            out = replace(out, "\(t)(?:[ \\t,]*\(t))+", with: t)
            for (open, close) in [("\"", "\""), ("'", "'"), ("`", "`"), ("\\(", "\\)"),
                                  ("\\[", "\\]"), ("\\{", "\\}"), ("<", ">"),
                                  ("\\(attached:", "\\)")] {
                out = replace(out, "\(open)[ \\t]*\(t)[ \\t]*\(close)", with: t)
            }
        }
        // A closing `(attached: …)` that still names something else keeps it.
        if let open = out.range(of: "(attached: ", options: .backwards),
           out[open.upperBound...].trimmingCharacters(in: .whitespacesAndNewlines).hasSuffix(")"),
           out[open.upperBound...].contains(t) {
            var tail = String(out[open.upperBound...])
            tail = replace(tail, "\(t)[ \\t]*,[ \\t]*", with: "")
            tail = replace(tail, "[ \\t]*,[ \\t]*\(t)", with: "")
            out = String(out[..<open.upperBound]) + tail
        }
        while let hit = out.range(of: t, options: .backwards) {
            var left = String(out[..<hit.lowerBound])
            var right = String(out[hit.upperBound...])
            while left.last == " " || left.last == "\t" { left.removeLast() }
            while right.first == " " || right.first == "\t" { right.removeFirst() }
            if left.isEmpty || left.last?.isNewline == true {
                if right.first?.isNewline == true { right.removeFirst() }
                out = left + right
            } else if right.isEmpty || right.first?.isNewline == true
                        || ",.;:!?)]}".contains(right.first ?? " ")
                        || "([{".contains(left.last ?? " ") {
                out = left + right
            } else {
                out = left + " " + right
            }
        }
        out = out.trimmingCharacters(in: .whitespacesAndNewlines)
        return out == stockWords ? "" : out
    }
}
