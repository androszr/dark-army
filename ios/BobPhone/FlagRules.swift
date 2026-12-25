import Foundation

// Feature flags as the Mac publishes them (`feature_flags.section`,
// `docs/feature-flags.md`), read-only: the phone decodes the section and draws
// it under Your Mac, Advanced (`FlagsView.swift`; `FlagsScreen` below holds its pure
// rules), and no flag verb is on either phone tuple. The one rule is
// `FlagRules.enabled`, byte-equal to the panel's `FlagsModels.swift` from
// `enum FlagRules {` down and table-equal to `feature_flags.enabled`
// (`test_feature_flag_rules.py`). `value` is this module's own tolerant
// helper (`Models.swift`).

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

/// The pure rules of the phone's flag rows (`FlagsView.swift`). Foundation-only: the
/// phone draws the daemon's own `summary`, `on` and `why` as sent and computes
/// no flag state.
enum FlagsScreen {
    /// Whether the Mac sends a flags section at all: "starting" and a damaged
    /// store are published (they carry a reason); an older Mac's absent
    /// section decodes to `FlagsSection()`, which is neither.
    static func published(_ section: FlagsSection) -> Bool {
        section.available || !section.reason.isEmpty
    }

    /// One project's row under a flag: the daemon's `on` membership and its
    /// own sentence.
    struct Place: Equatable, Identifiable {
        let root: String
        let project: String
        let version: String
        let why: String
        let on: Bool
        var id: String { root }
    }

    static func name(_ project: FlagProject) -> String {
        project.project.isEmpty
            ? URL(fileURLWithPath: project.root).lastPathComponent
            : project.project
    }

    /// One `Place` per project, in the section's order. A `why` shorter than
    /// `projects` never indexes out of range.
    static func places(_ flag: FeatureFlag, in section: FlagsSection) -> [Place] {
        section.projects.enumerated().map { index, project in
            let on = flag.on.contains(index)
            let said = index < flag.why.count ? flag.why[index] : ""
            return Place(root: project.root, project: name(project),
                         version: project.version,
                         why: said.isEmpty ? (on ? "on" : "off") : said,
                         on: on)
        }
    }

    static func countLine(_ flag: FeatureFlag, in section: FlagsSection) -> String {
        let total = section.projects.count
        if total == 0 { return "no projects enrolled" }
        let n = flag.on.filter { $0 >= 0 && $0 < total }.count
        if n == 0 { return "on in no project" }
        return "on in \(n) of \(total) projects"
    }

    /// The row's tag: on everywhere, nowhere, or in some projects.
    static func tag(_ flag: FeatureFlag, in section: FlagsSection) -> String {
        let total = section.projects.count
        let n = flag.on.filter { $0 >= 0 && $0 < total }.count
        if n == 0 { return "Off" }
        return n == total ? "On" : "On in \(n) of \(total)"
    }

    static let readOnlyLine = "Read-only here: switches are changed in Dark Army's Flags window on the Mac."
    static let emptyLine = "No flags yet. Make one in Dark Army's Flags window on the Mac."
}

// Byte-equal from the next line down in the panel's `FlagsModels.swift`.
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
