import Foundation

/// Whether a picture of the Mac is older than the one the phone already
/// applied, by the Mac's own time on each. Pure.
///
/// Pictures overtake each other with no network fault: a check-in's answer is
/// read off the main thread while a push applies at once, and the Mac can send
/// a later-built check-in first.
enum PictureOrder {
    /// The newest picture applied, by the Mac's clock, and its pairing.
    struct Held: Equatable {
        var token = ""
        var stamp = 0.0
    }

    /// What was held when a check-in was asked for, on the phone's clock.
    struct Ask {
        var at: Double
        var held: Held
    }

    /// `ask` nil is a push: nobody asked for it.
    ///
    /// An older answer that was asked for is late only if something newer
    /// landed meanwhile. If nothing did, the Mac answered after making what is
    /// held, so its clock stepped back and the picture is current: that is the
    /// way out of holding an old picture for ever.
    static func isLate(stamp: Double, token: String, held: Held, ask: Ask?) -> Bool {
        guard stamp > 0, held.stamp > 0, token == held.token,
              stamp < held.stamp else { return false }
        guard let ask else { return true }
        return ask.held != held
    }
}
