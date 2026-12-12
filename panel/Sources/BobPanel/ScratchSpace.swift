import Foundation

/// `GET /api/scratch-space`'s answer: how much room the agents' temporary
/// folders take, split by the daemon's own verdict into what stays and what a
/// press would free now. Figures only — the daemon sends no path and the
/// panel derives none: `totalBytes = keptBytes + freeableBytes` is the
/// daemon's arithmetic. Every key decodes through a default, so an older
/// daemon (404, nil) or a newer one never blanks the group.
struct ScratchSpaceReport: Decodable, Hashable {
    var available = false
    /// Wall clock, seconds since the epoch; 0 when never measured.
    var measuredAt: Double = 0
    var totalBytes: Int64 = 0
    var keptBytes: Int64 = 0
    var keptCount = 0
    var freeableBytes: Int64 = 0
    var freeableCount = 0
    /// False when the daemon could not scan which programs use the folders;
    /// it then counts everything as in use and the press removes nothing.
    var processesChecked = true
    var complete = true

    enum CodingKeys: String, CodingKey {
        case available, complete
        case measuredAt = "measured_at"
        case totalBytes = "total_bytes"
        case keptBytes = "kept_bytes"
        case keptCount = "kept_count"
        case freeableBytes = "freeable_bytes"
        case freeableCount = "freeable_count"
        case processesChecked = "processes_checked"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        measuredAt = c.value(.measuredAt, 0)
        totalBytes = c.value(.totalBytes, 0)
        keptBytes = c.value(.keptBytes, 0)
        keptCount = c.value(.keptCount, 0)
        freeableBytes = c.value(.freeableBytes, 0)
        freeableCount = c.value(.freeableCount, 0)
        processesChecked = c.value(.processesChecked, true)
        complete = c.value(.complete, true)
    }
}

/// `POST /api/action {"action":"scratch_free"}`'s answer, on a 200 or a 409.
struct ScratchFreeResult: Decodable {
    var ok = false
    var detail = ""
    var freedBytes: Int64 = 0
    var freedCount = 0
    var report: ScratchSpaceReport?

    enum CodingKeys: String, CodingKey {
        case ok, detail, report
        case freedBytes = "freed_bytes"
        case freedCount = "freed_count"
    }

    init(ok: Bool = false, detail: String = "") {
        self.ok = ok
        self.detail = detail
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        ok = c.value(.ok, false)
        detail = c.value(.detail, "")
        freedBytes = c.value(.freedBytes, 0)
        freedCount = c.value(.freedCount, 0)
        report = c.maybe(.report)
    }
}

/// The words and the small rules of Settings ▸ Advanced ▸ Temporary folders.
/// Foundation only; nothing here spins — "Measuring…" and "Freeing…" are
/// words, as everywhere in the panel.
enum ScratchSpaceRules {
    static let measureTitle = "Measure again"
    static let freeingTitle = "Freeing…"
    static let measuringTitle = "Measuring…"
    static let unmeasuredTitle = "Not measured yet"
    static let unavailableTitle = "Unavailable on this build"
    static let unscannedTitle = "Could not check which programs are using these folders"
    static let couldNotMeasure = "Could not measure"
    static let partialSuffix = " (some folders could not be read)"
    static let freeTooltip =
        "Only folders no running agent owns, no program is using, untouched for "
        + "five minutes, and holding no card worktrees."

    /// Decimal units, as Finder shows them: "<1 MB", "840 MB", "13.1 GB".
    static func amount(_ bytes: Int64) -> String {
        if bytes < 1_000_000 { return "<1 MB" }
        if bytes < 1_000_000_000 { return "\(bytes / 1_000_000) MB" }
        let tenths = (bytes + 50_000_000) / 100_000_000
        return "\(tenths / 10).\(tenths % 10) GB"
    }

    static func folders(_ count: Int) -> String {
        count == 1 ? "1 folder" : "\(count) folders"
    }

    /// A local clock time, absolute, so nothing ticks in Settings.
    static func clock(_ epoch: Double) -> String {
        let f = DateFormatter()
        f.dateFormat = "HH:mm"
        return f.string(from: Date(timeIntervalSince1970: epoch))
    }

    static func totalTitle(_ r: ScratchSpaceReport?, measuring: Bool) -> String {
        if let r, r.available {
            return "Agents' temporary folders: \(amount(r.totalBytes))"
        }
        if r == nil { return measuring ? measuringTitle : unmeasuredTitle }
        return unavailableTitle
    }

    static func keptTitle(_ r: ScratchSpaceReport) -> String {
        "In use by running agents: \(amount(r.keptBytes)) (\(folders(r.keptCount)))"
    }

    static func freeableTitle(_ r: ScratchSpaceReport) -> String {
        "Can be freed now: \(amount(r.freeableBytes)) (\(folders(r.freeableCount)))"
    }

    static func measuredTitle(_ r: ScratchSpaceReport) -> String {
        if !r.processesChecked { return unscannedTitle }
        // A walk that could not read every entry undercounts: say so, rather
        // than present a partial figure as the whole.
        return "Measured at \(clock(r.measuredAt))" + (r.complete ? "" : partialSuffix)
    }

    /// The note after a measure: a failure says so; a later success clears
    /// that failure, and leaves a press's own line alone.
    static func noteAfterMeasure(_ note: String, succeeded: Bool) -> String {
        if !succeeded { return couldNotMeasure }
        return note == couldNotMeasure ? "" : note
    }

    static func freeTitle(_ r: ScratchSpaceReport?, armed: Bool, freeing: Bool) -> String {
        if freeing { return freeingTitle }
        guard let r, r.available else { return "Free…" }
        return armed ? armedTitle(r.freeableBytes) : "Free \(amount(r.freeableBytes))…"
    }

    static func armedTitle(_ bytes: Int64) -> String {
        "Press again to free \(amount(bytes))"
    }

    /// Whether the Free row can be pressed at all.
    static func canFree(_ r: ScratchSpaceReport?, measuring: Bool, freeing: Bool) -> Bool {
        guard let r, r.available, r.processesChecked else { return false }
        return r.freeableBytes > 0 && !measuring && !freeing
    }

    /// What the block says once a press has answered: the daemon's real
    /// figure, never the armed one.
    static func freedLine(_ result: ScratchFreeResult, at date: Date = Date()) -> String {
        guard result.ok else {
            return result.detail.isEmpty ? "Could not free space" : result.detail
        }
        let when = clock(date.timeIntervalSince1970)
        if result.freedCount == 0 { return "Nothing needed freeing at \(when)" }
        return "Freed \(amount(result.freedBytes)) from "
            + "\(folders(result.freedCount)) at \(when)"
    }

    /// The page measures when it is shown and not already busy; never on a
    /// timer, never while another section is open.
    static func shouldMeasure(section: SettingsSectionID, measuring: Bool) -> Bool {
        section == .advanced && !measuring
    }

    /// A new report that moves the freeable figure disarms the button, so the
    /// armed label never names a stale amount.
    static func disarmsOnNewReport(old: ScratchSpaceReport?, new: ScratchSpaceReport) -> Bool {
        (old?.freeableBytes ?? 0) != new.freeableBytes
    }
}
