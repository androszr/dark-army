import SwiftUI

/// The line at the top of the panel while the away link has been broken for
/// five minutes (`Devices.awayOutage`): the daemon's sentence verbatim, since
/// when, and one button to the setting that fixes most causes. No Dismiss:
/// it leaves when the link answers again or Away access is off.
struct AwayLinkBanner: View {
    let outage: AwayOutage?
    /// The frame's clock (`generated_at`).
    var frameClock: Double = 0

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

    var body: some View {
        if let outage {
            HStack(alignment: .top, spacing: 10) {
                Image(systemName: "exclamationmark.triangle")
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.attention)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(outage.line)
                        .font(Theme.prose(11, weight: .semibold))
                        .foregroundStyle(Theme.attention)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(Self.sinceLine(since: outage.since, now: frameClock))
                        .font(Theme.prose(11))
                        .foregroundStyle(Theme.text)
                }
                Spacer(minLength: 8)
                Button(Self.button) {
                    NotificationCenter.default.post(name: .panelOpenSettingsRow,
                                                    object: Self.settingsRow)
                }
                .buttonStyle(AlarmOutline(variant: .primary, size: 11))
                .clickable(true)
                .reportsKeyboardFocus()
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.attention.opacity(0.08))
            .overlay(alignment: .bottom) {
                Rectangle().fill(Theme.hair).frame(height: 1)
            }
            .accessibilityElement(children: .contain)
        }
    }
}
