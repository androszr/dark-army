import Foundation

/// `GET /api/pilot-lessons`'s answer (`docs/pilot-lessons.md`): the pilots'
/// one shared page of lessons about running a goal, and its kept versions.
/// Every key decodes through the tolerant `value(_:_:)`, so an older or newer
/// daemon never blanks the page.
struct PilotLessonsReport: Decodable, Equatable {
    var available = false
    var version = 0
    var text = ""
    var limit = 8000
    var keep = 30
    var versions: [PilotLessonsVersion] = []
    /// The daemon's sentence when the file could not be read.
    var problem = ""

    enum CodingKeys: String, CodingKey {
        case available, version, text, limit, keep, versions, problem
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        version = c.value(.version, 0)
        text = c.value(.text, "")
        limit = c.value(.limit, 8000)
        keep = c.value(.keep, 30)
        versions = c.value(.versions, [PilotLessonsVersion]())
        problem = c.value(.problem, "")
    }
}

/// One kept version. The `label` is the daemon's own words
/// (`pilot_lessons.version_label`): who wrote it and when.
struct PilotLessonsVersion: Decodable, Equatable, Identifiable {
    var version = 0
    var label = ""
    var chars = 0
    var text = ""
    var current = false

    var id: Int { version }

    enum CodingKeys: String, CodingKey {
        case version, label, chars, text, current
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        version = c.value(.version, 0)
        label = c.value(.label, "")
        chars = c.value(.chars, 0)
        text = c.value(.text, "")
        current = c.value(.current, false)
    }
}

/// `POST /api/action`'s answer to Save and Restore, on a 200 or a 409.
struct PilotLessonsResult: Decodable, Equatable {
    var ok = false
    var detail = ""
    var version = 0

    enum CodingKeys: String, CodingKey { case ok, detail, version }

    init(ok: Bool = false, detail: String = "", version: Int = 0) {
        self.ok = ok
        self.detail = detail
        self.version = version
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        ok = c.value(.ok, false)
        detail = c.value(.detail, "")
        version = c.value(.version, 0)
    }
}

/// What the page computes itself: the counter and whether Save and Restore
/// are pressable. Everything else is drawn from the daemon's report. Pure.
enum PilotLessonsRules {
    /// Unicode scalars, which is what Python's `len` counts; `String.count`
    /// counts grapheme clusters and would disagree on an emoji sequence.
    static func count(_ text: String) -> Int { text.unicodeScalars.count }

    static func counter(_ text: String, limit: Int = 8000) -> String {
        "\(grouped(count(text))) / \(grouped(limit))"
    }

    static func overCap(_ text: String, limit: Int = 8000) -> Bool {
        count(text) > limit
    }

    static func overCapLine(_ text: String, limit: Int = 8000) -> String {
        "The lessons are \(grouped(count(text))) characters; the limit is "
            + "\(grouped(limit)). Shorten them to save."
    }

    static func canSave(draft: String, loaded: String, busy: Bool,
                        limit: Int = 8000) -> Bool {
        !busy && draft != loaded && !overCap(draft, limit: limit)
    }

    static func canRestore(dirty: Bool, busy: Bool, current: Bool) -> Bool {
        !dirty && !busy && !current
    }

    static let dirtyRestoreNote = "Save or undo your edit first"

    /// Whether the page re-reads when it appears. Not while an edit is
    /// unsaved: the re-read would replace the draft with the daemon's text,
    /// and keeping the draft over a newer report would base the next Save on
    /// a version the person never read, slipping past the stale check.
    static func rereadOnAppear(loaded: PilotLessonsReport?, draft: String) -> Bool {
        guard let loaded else { return true }
        return draft == loaded.text
    }

    private static func grouped(_ n: Int) -> String {
        let digits = String(n)
        var out = ""
        for (i, ch) in digits.reversed().enumerated() {
            if i > 0 && i % 3 == 0 { out.append(",") }
            out.append(ch)
        }
        return String(out.reversed())
    }
}
