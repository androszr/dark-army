import Foundation

/// The Maintenance section of `/api/state` (`BobDaemon.maintenance_snapshot`,
/// docs/maintenance-runs.md). `ReviewSection`'s tolerant shape: `available`
/// is stated by the daemon and decodes false when the section is absent (an
/// older daemon); every other key goes through the tolerant helpers and the
/// chore list decodes element by element, so one malformed chore drops that
/// chore and never the frame. Chores are keyed by chore id and `line` is
/// prose the daemon composed: the panel draws it verbatim and re-derives
/// nothing. Never a handle, a path or a run id.
struct MaintenanceSection: Decodable, Equatable {
    var available = false
    var enabled = false
    var hour = 3
    var windowHours = 4
    var chores: [MaintenanceChore] = []

    enum CodingKeys: String, CodingKey {
        case available, enabled, hour, chores
        case windowHours = "window_hours"
    }

    init(available: Bool = false, enabled: Bool = false, hour: Int = 3,
         windowHours: Int = 4, chores: [MaintenanceChore] = []) {
        self.available = available
        self.enabled = enabled
        self.hour = hour
        self.windowHours = windowHours
        self.chores = chores
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        enabled = c.value(.enabled, false)
        hour = c.value(.hour, 3)
        windowHours = c.value(.windowHours, 4)
        let rows: [ReviewLossy<MaintenanceChore>] = c.value(.chores, [])
        chores = rows.compactMap(\.value)
    }

    func chore(id: String) -> MaintenanceChore? { chores.first { $0.id == id } }
}

struct MaintenanceChore: Decodable, Equatable, Identifiable {
    var id = ""
    var title = ""
    var enabled = false
    var line = ""

    enum CodingKeys: String, CodingKey { case id, title, enabled, line }

    init(id: String = "", title: String = "", enabled: Bool = false,
         line: String = "") {
        self.id = id
        self.title = title
        self.enabled = enabled
        self.line = line
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        title = c.value(.title, "")
        enabled = c.value(.enabled, false)
        line = c.value(.line, "")
        // A chore with no id cannot be switched or drawn: drop it.
        if id.isEmpty {
            throw DecodingError.dataCorrupted(.init(
                codingPath: decoder.codingPath, debugDescription: "no chore id"))
        }
    }
}
