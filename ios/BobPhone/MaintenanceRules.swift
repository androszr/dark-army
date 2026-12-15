import Foundation

// Scheduled maintenance as the Mac publishes it (`maintenance.snapshot`,
// docs/maintenance-runs.md): the schedule's master switch, the start hour
// and one `line` per chore. The Mac composes every line and the phone draws
// it verbatim; nothing here re-derives a hold, a clock or a count. The two
// switches go out as `set_maintenance` / `set_maintenance_chore` and are
// held (`PhoneClient.settlingPreferences`) until a snapshot reports them.
// The start hour stays at the desk. The decoded section (`MaintenanceSection`)
// and the settling rule (`MaintenanceSection.landed`) live in `Models.swift`
// beside the snapshot that carries them, so every build that compiles the
// snapshot has them; this file holds the screen's words and the tile's rule.

enum MaintenanceRules {
    static let masterLabel = "Run maintenance at night"
    static let unsupportedLine =
        "Maintenance opens here once the Mac's Dark Army runs scheduled chores."
    static let readOnlyLine =
        "This Mac shows the schedule but does not take switches from the phone."
    static let deskLine = "The start hour is set at the desk."

    /// Whether the Mac lights the tile: it states the markers and publishes
    /// the section.
    static func lit(supported: Bool, section: MaintenanceSection) -> Bool {
        supported && section.available
    }
}
