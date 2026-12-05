import Foundation

/// `ScoutReportRow.dateLine`, memoised outside the byte-pinned
/// `ScoutReports.swift` (the phone's copy of `ScoutDateLines`, in
/// `ios/BobPhone/ScoutReportsView.swift`, does the same). The line allocates
/// up to two `DateFormatter`s per row; a list of reports built it for every
/// row on every fold. The key holds everything the line reads - the day, the
/// file's time, the locale and the time zone - so a changed zone or locale is
/// a different entry.
@MainActor
enum ScoutDateLines {
    private struct Key: Hashable {
        let day: String
        let writtenAt: Double
        let locale: String
        let zone: String
    }
    private static var held: [Key: String] = [:]
    private static let capacity = 512
    private(set) static var computed = 0

    static func line(_ row: ScoutReportRow) -> String {
        let key = Key(day: row.day, writtenAt: row.writtenAt,
                      locale: Locale.current.identifier,
                      zone: TimeZone.current.identifier)
        if let hit = held[key] { return hit }
        let made = row.dateLine
        computed += 1
        if held.count >= capacity { held.removeAll() }
        held[key] = made
        return made
    }
}
