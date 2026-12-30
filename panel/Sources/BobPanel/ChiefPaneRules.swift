import Foundation

/// The words and counts of the Chief Agent's **Queue | Chat** switch: one
/// shared spec, Foundation only so the host suite runs it under `swiftc` and
/// the Mac's card can mirror it byte for byte.
enum ChiefPaneRules {
    static let queueName = "Queue"
    static let chatName = "Chat"

    /// What the Queue segment says after its name.
    struct Badge: Equatable {
        /// The awake number, `""` while the Mac has sent no picture.
        var count: String
        /// ` · 1 snoozed`, else `""`.
        var rest: String
        /// The whole segment as VoiceOver says it.
        var spoken: String
        /// The number is coral: an awake question waits.
        var calls: Bool
    }

    /// `known` is false before the Mac's first picture: a zero then would be
    /// a guess, so the segment says its name alone.
    static func queue(awake: Int, snoozed: Int, known: Bool) -> Badge {
        guard known else { return Badge(count: "", rest: "", spoken: queueName, calls: false) }
        let waits: String
        switch awake {
        case 0: waits = "no question waits"
        case 1: waits = "1 question waits"
        default: waits = "\(awake) questions wait"
        }
        let later = snoozed > 0 ? "\(snoozed) snoozed" : ""
        return Badge(count: String(awake),
                     rest: later.isEmpty ? "" : " \u{00B7} \(later)",
                     spoken: [queueName, waits, later].filter { !$0.isEmpty }.joined(separator: ", "),
                     calls: awake > 0)
    }

    /// The segment's words: `Queue · 2 · 1 snoozed`, or `Queue`.
    static func words(_ badge: Badge) -> String {
        badge.count.isEmpty ? queueName : "\(queueName) \u{00B7} \(badge.count)\(badge.rest)"
    }
}
