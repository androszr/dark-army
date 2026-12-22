import Foundation

/// **Web addresses in plain words**, written with or without a scheme
/// (`plans/2026-12-22-queue-shares-one-scroll.md`, step 7). Pure. The system
/// detector finds them; this rule keeps only what a person would call a web
/// address, because `README.md`, `build.sh` and `Dark Army.app` look like
/// domains to it. Only `http` and `https` ever come out.
enum WebAddresses {
    struct Link: Equatable {
        let range: NSRange
        let url: URL
    }

    /// The endings that make a bare `name.ending` an address without a path.
    static let bareEndings: Set<String> = ["com", "org", "net", "io", "ai", "dev"]
    /// Endings that are file extensions first: never an address without a
    /// scheme.
    static let fileEndings: Set<String> = [
        "md", "sh", "py", "rs", "ts", "app", "zip", "mov", "pl",
    ]
    /// A scheme-less match straight after one of these is the middle of a
    /// path, an email address or another scheme's address.
    private static let joiners = CharacterSet.alphanumerics
        .union(CharacterSet(charactersIn: "/\\@.-_~:"))

    private static let detector = try? NSDataDetector(
        types: NSTextCheckingResult.CheckingType.link.rawValue)

    static func find(in text: String) -> [Link] {
        // Nothing without a dot or a scheme can be an address.
        guard let detector, text.contains(".") || text.contains("://") else { return [] }
        let ns = text as NSString
        return detector.matches(in: text, range: NSRange(location: 0, length: ns.length))
            .compactMap { match in
                guard let url = match.url, Markdown.isWebLink(url) else { return nil }
                let written = ns.substring(with: match.range)
                let lower = written.lowercased()
                if lower.hasPrefix("http://") || lower.hasPrefix("https://") {
                    return Link(range: match.range, url: url)
                }
                guard !lower.contains("://"), standsAlone(ns, at: match.range.location),
                      looksLikeWeb(lower),
                      var parts = URLComponents(url: url, resolvingAgainstBaseURL: false)
                else { return nil }
                parts.scheme = "https"
                return parts.url.map { Link(range: match.range, url: $0) }
            }
    }

    private static func standsAlone(_ text: NSString, at start: Int) -> Bool {
        guard start > 0, let before = Unicode.Scalar(text.character(at: start - 1))
        else { return true }
        return !joiners.contains(before)
    }

    /// `written` is lowercased and has no scheme.
    private static func looksLikeWeb(_ written: String) -> Bool {
        let cut = written.firstIndex { "/?#".contains($0) }
        let authority = written[..<(cut ?? written.endIndex)]
        guard !authority.contains("@") else { return false }
        let host = authority.prefix { $0 != ":" }
        let labels = host.split(separator: ".")
        guard labels.count > 1, let ending = labels.last.map(String.init),
              !fileEndings.contains(ending) else { return false }
        let hasPath = cut.map { written[$0] == "/" && written.index(after: $0) < written.endIndex }
            ?? false
        return written.hasPrefix("www.") || hasPath || bareEndings.contains(ending)
    }
}
