import Foundation

/// The words of the banner drawn while the away link has been broken for
/// five minutes (`Devices.awayOutage`, `WindowBanners`): the daemon's sentence
/// verbatim, since when, and one button to the setting that fixes most
/// causes. No Dismiss: it leaves when the link answers again or Away access
/// is off.
enum AwayLinkBanner {
    static let button = "Relay address…"
    static let settingsRow = "custom:relayAddress"

    /// "Since 14:02 · 7m" — the age against the frame's clock, never
    /// negative, and nothing for an unstated moment.
    static func sinceLine(since: Double, now: Double,
                          timeZone: TimeZone = .current) -> String {
        guard since > 0 else { return "" }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = timeZone
        let age = max(0, now - since)
        formatter.dateFormat = age < 86_400 ? "HH:mm" : "d MMM HH:mm"
        let at = formatter.string(from: Date(timeIntervalSince1970: since))
        guard now > 0 else { return "Since \(at)" }
        return "Since \(at) · \(SettingsMenuModel.relativeSpan(age))"
    }
}
