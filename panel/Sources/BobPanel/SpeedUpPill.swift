import SwiftUI

/// What the top bar shows of a speed-up, and when. Pure, so a test can say
/// it without a window: the pill is absent with an empty list.
enum SpeedUpPillRules {
    /// The speed-up the bar draws: the first, since one runs at a time
    /// (`SPEED_UP_MAX_ACTIVE`); the wire is a list so a later card can widen it.
    static func shown(_ list: [SpeedUp]) -> SpeedUp? { list.first }
}

