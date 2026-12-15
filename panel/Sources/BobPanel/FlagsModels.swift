import Foundation

// Feature flags as the daemon publishes them (`feature_flags.section`,
// `docs/feature-flags.md`). The panel decides nothing: `on`, `why` and
// `summary` are the daemon's words, drawn verbatim. The only rule here is
// `FlagRules.enabled`, byte-pinned to `ios/BobPhone/FlagRules.swift` and
// table-equal to `feature_flags.enabled` (`test_feature_flag_rules.py`).

/// One element that may fail to decode without taking its array with it.
struct FlagLossy<T: Decodable>: Decodable {
    let value: T?
    init(from decoder: Decoder) throws { value = try? T(from: decoder) }
}

struct FlagProject: Decodable, Equatable, Identifiable {
    var root = ""
    var project = ""
    var version = ""
    /// The 12-character short commit; `""` for a root that is not a checkout.
    var head = ""
    var id: String { root }

    enum CodingKeys: String, CodingKey { case root, project, version, head }

    init(root: String = "", project: String = "", version: String = "",
         head: String = "") {
        self.root = root
        self.project = project
        self.version = version
        self.head = head
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        root = c.value(.root, "")
        project = c.value(.project, "")
        version = c.value(.version, "")
        head = c.value(.head, "")
    }
}

struct FeatureFlag: Decodable, Equatable, Identifiable {
    var key = ""
    var description = ""
    var location = ""
    var enabled = false
    /// Enrolled roots; empty means every enrolled project.
    var projects: [String] = []
    var fromVersion = ""
    var fromCommit = ""
    /// `mac`, `phone:<device id>`, `person:<label>`; empty means everyone.
    var audiences: [String] = []
    var revision = 0
    var updatedAt: Double = 0
    /// The line both clients draw (`feature_flags.summary`).
    var summary = ""
    /// Indices into the section's `projects` where the flag is on.
    var on: [Int] = []
    /// One sentence per project, parallel to the section's `projects`.
    var why: [String] = []
    var id: String { key }

    enum CodingKeys: String, CodingKey {
        case key, description, location, enabled, projects, audiences
        case revision, summary, on, why
        case fromVersion = "from_version"
        case fromCommit = "from_commit"
        case updatedAt = "updated_at"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        key = c.value(.key, "")
        description = c.value(.description, "")
        location = c.value(.location, "")
        enabled = c.value(.enabled, false)
        projects = c.value(.projects, [])
        fromVersion = c.value(.fromVersion, "")
        fromCommit = c.value(.fromCommit, "")
        audiences = c.value(.audiences, [])
        revision = c.value(.revision, 0)
        updatedAt = c.value(.updatedAt, 0)
        summary = c.value(.summary, "")
        on = c.value(.on, [])
        why = c.value(.why, [])
    }
}

struct FlagsSection: Decodable, Equatable {
    var available = false
    var reason = ""
    var revision = 0
    var maxFlags = 64
    /// Dark Army's own checkout: the root `FlagRules` is asked about for
    /// Dark Army's own code.
    var ownRoot = ""
    var projects: [FlagProject] = []
    var flags: [FeatureFlag] = []

    enum CodingKeys: String, CodingKey {
        case available, reason, revision, projects, flags
        case maxFlags = "max_flags"
        case ownRoot = "own_root"
    }

    init() {}

    /// A present section that is not an object throws (the frame is
    /// rejected); every field inside defaults, and a malformed project or
    /// flag drops itself, never the frame.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        reason = c.value(.reason, "")
        revision = c.value(.revision, 0)
        maxFlags = c.value(.maxFlags, 64)
        ownRoot = c.value(.ownRoot, "")
        let rows: [FlagLossy<FlagProject>] = c.value(.projects, [])
        projects = rows.compactMap(\.value)
        let found: [FlagLossy<FeatureFlag>] = c.value(.flags, [])
        flags = found.compactMap(\.value)
    }

    func flag(key: String) -> FeatureFlag? { flags.first { $0.key == key } }
}

/// `GET /api/flags`: every project with each flag's answer and its reason.
struct FlagReportFlag: Decodable, Equatable, Identifiable {
    var key = ""
    var on = false
    var why = ""
    var id: String { key }

    enum CodingKeys: String, CodingKey { case key, on, why }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        key = c.value(.key, "")
        on = c.value(.on, false)
        why = c.value(.why, "")
    }
}

struct FlagReportProject: Decodable, Equatable, Identifiable {
    var root = ""
    var project = ""
    var version = ""
    var head = ""
    var flags: [FlagReportFlag] = []
    var id: String { root }

    enum CodingKeys: String, CodingKey { case root, project, version, head, flags }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        root = c.value(.root, "")
        project = c.value(.project, "")
        version = c.value(.version, "")
        head = c.value(.head, "")
        let rows: [FlagLossy<FlagReportFlag>] = c.value(.flags, [])
        flags = rows.compactMap(\.value)
    }
}

struct FlagReport: Decodable, Equatable {
    var available = false
    var reason = ""
    var revision = 0
    var projects: [FlagReportProject] = []

    enum CodingKeys: String, CodingKey { case available, reason, revision, projects }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        reason = c.value(.reason, "")
        revision = c.value(.revision, 0)
        let rows: [FlagLossy<FlagReportProject>] = c.value(.projects, [])
        projects = rows.compactMap(\.value)
    }
}

// Byte-equal from the next line down in `ios/BobPhone/FlagRules.swift`.
enum FlagRules {
    /// Whether `key` is on in `root` for `audience` (`"mac"`,
    /// `"phone:<device id>"`): the daemon's own `on` for that project, and the
    /// flag's audiences empty or naming `audience`. A person's label is never
    /// the Mac, so `"person:…"` never matches `"mac"`. Unknown key or unknown
    /// root is off.
    static func enabled(_ key: String, root: String, audience: String,
                        in section: FlagsSection) -> Bool {
        guard let index = section.projects.firstIndex(where: { $0.root == root }),
              let flag = section.flags.first(where: { $0.key == key }),
              flag.on.contains(index) else { return false }
        return flag.audiences.isEmpty || flag.audiences.contains(audience)
    }
}
