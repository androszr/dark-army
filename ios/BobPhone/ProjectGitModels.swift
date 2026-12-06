import Foundation

/// One project's own git state (`GET /api/project-git`): the branch its
/// checkout is on, how far from its upstream, an operation in progress, the
/// changed files with counts, the last commits and the stash count. Decoded
/// tolerantly — one absent key never blanks the page.
struct ProjectGitPage: Decodable, Equatable {
    struct File: Decodable, Equatable, Identifiable {
        var id: Int { index }
        var index = 0
        var path = ""
        var x = ""
        var y = ""
        var word = ""
        var added = 0
        var removed = 0

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            index = (try? c.decodeIfPresent(Int.self, forKey: .index)) ?? 0
            path = (try? c.decodeIfPresent(String.self, forKey: .path)) ?? ""
            x = (try? c.decodeIfPresent(String.self, forKey: .x)) ?? ""
            y = (try? c.decodeIfPresent(String.self, forKey: .y)) ?? ""
            word = (try? c.decodeIfPresent(String.self, forKey: .word)) ?? ""
            added = (try? c.decodeIfPresent(Int.self, forKey: .added)) ?? 0
            removed = (try? c.decodeIfPresent(Int.self, forKey: .removed)) ?? 0
        }

        enum CodingKeys: String, CodingKey { case index, path, x, y, word, added, removed }
    }

    struct Commit: Decodable, Equatable, Identifiable {
        var id: String { sha }
        var sha = ""
        var subject = ""
        var at: Double = 0
        var author = ""
        /// `true`: the upstream holds it; `false`: local only, not pushed;
        /// `nil`: the branch has no upstream (or an older daemon).
        var pushed: Bool?

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            sha = (try? c.decodeIfPresent(String.self, forKey: .sha)) ?? ""
            subject = (try? c.decodeIfPresent(String.self, forKey: .subject)) ?? ""
            at = (try? c.decodeIfPresent(Double.self, forKey: .at)) ?? 0
            author = (try? c.decodeIfPresent(String.self, forKey: .author)) ?? ""
            pushed = try? c.decodeIfPresent(Bool.self, forKey: .pushed)
        }

        enum CodingKeys: String, CodingKey { case sha, subject, at, author, pushed }
    }

    var available = false
    var project = ""
    var branch = ""
    var detached = false
    var upstream = ""
    var ahead = 0
    var behind = 0
    var operation = ""
    var files: [File] = []
    var filesTotal = 0
    var truncated = false
    var commits: [Commit] = []
    var stash = 0
    var clean = true
    var reason = ""

    enum CodingKeys: String, CodingKey {
        case available, project, branch, detached, upstream, ahead, behind
        case operation, files, truncated, commits, stash, clean, reason
        case filesTotal = "files_total"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = (try? c.decodeIfPresent(Bool.self, forKey: .available)) ?? false
        project = (try? c.decodeIfPresent(String.self, forKey: .project)) ?? ""
        branch = (try? c.decodeIfPresent(String.self, forKey: .branch)) ?? ""
        detached = (try? c.decodeIfPresent(Bool.self, forKey: .detached)) ?? false
        upstream = (try? c.decodeIfPresent(String.self, forKey: .upstream)) ?? ""
        ahead = (try? c.decodeIfPresent(Int.self, forKey: .ahead)) ?? 0
        behind = (try? c.decodeIfPresent(Int.self, forKey: .behind)) ?? 0
        operation = (try? c.decodeIfPresent(String.self, forKey: .operation)) ?? ""
        files = (try? c.decodeIfPresent([File].self, forKey: .files)) ?? []
        filesTotal = (try? c.decodeIfPresent(Int.self, forKey: .filesTotal)) ?? 0
        truncated = (try? c.decodeIfPresent(Bool.self, forKey: .truncated)) ?? false
        commits = (try? c.decodeIfPresent([Commit].self, forKey: .commits)) ?? []
        stash = (try? c.decodeIfPresent(Int.self, forKey: .stash)) ?? 0
        clean = (try? c.decodeIfPresent(Bool.self, forKey: .clean)) ?? true
        reason = (try? c.decodeIfPresent(String.self, forKey: .reason)) ?? ""
    }
}

/// One changed file's diff against `HEAD`, chosen by the listing's index.
struct ProjectGitDiff: Decodable, Equatable {
    var available = false
    var index = 0
    var path = ""
    var text = ""
    var truncated = false
    var reason = ""

    enum CodingKeys: String, CodingKey { case available, index, path, text, truncated, reason }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = (try? c.decodeIfPresent(Bool.self, forKey: .available)) ?? false
        index = (try? c.decodeIfPresent(Int.self, forKey: .index)) ?? 0
        path = (try? c.decodeIfPresent(String.self, forKey: .path)) ?? ""
        text = (try? c.decodeIfPresent(String.self, forKey: .text)) ?? ""
        truncated = (try? c.decodeIfPresent(Bool.self, forKey: .truncated)) ?? false
        reason = (try? c.decodeIfPresent(String.self, forKey: .reason)) ?? ""
    }
}
