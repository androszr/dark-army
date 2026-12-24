import SwiftUI

/// Whether the picture on screen is live, still arriving, or old.
enum WindowLink: Equatable {
    /// No picture yet.
    case connecting
    case live
    /// Dark Army has not answered; the picture is as of `since`.
    case silent(since: Date)

    var isSilent: Bool {
        if case .silent = self { return true }
        return false
    }
}

/// When a picture is called old: the link lost, at least 12 seconds since
/// Dark Army was last heard, and at least 2 since the window asked (a window
/// opened on an hour-old picture shows it for two seconds, not an hour).
enum WindowLinkRule {
    static let quietAfter: TimeInterval = 12
    static let askedGrace: TimeInterval = 2

    static func link(connected: Bool, heardAt: Date?, askedAt: Date?,
                     now: Date) -> WindowLink {
        guard let heardAt else { return .connecting }
        if connected { return .live }
        guard now.timeIntervalSince(heardAt) >= quietAfter,
              now.timeIntervalSince(askedAt ?? heardAt) >= askedGrace else { return .live }
        return .silent(since: heardAt)
    }

    /// Seconds until the answer can change, or nil when nothing is pending.
    static func wait(connected: Bool, heardAt: Date?, askedAt: Date?,
                     now: Date) -> TimeInterval? {
        guard let heardAt, !connected else { return nil }
        let due = max(heardAt.addingTimeInterval(quietAfter),
                      (askedAt ?? heardAt).addingTimeInterval(askedGrace))
        let left = due.timeIntervalSince(now)
        return left > 0 ? left : nil
    }

    /// "14:02", in the person's own clock.
    static func stamp(_ date: Date, locale: Locale = .current,
                      zone: TimeZone = .current) -> String {
        let format = DateFormatter()
        format.locale = locale
        format.timeZone = zone
        format.dateFormat = "HH:mm"
        return format.string(from: date)
    }
}

/// Dims and greys a surface while the picture is old. Everything stays
/// readable and scrollable: nothing is disabled.
private struct StalePictureModifier: ViewModifier {
    let link: WindowLink

    func body(content: Content) -> some View {
        content
            .saturation(link.isSilent ? 0.25 : 1)
            .opacity(link.isSilent ? 0.6 : 1)
    }
}

extension View {
    func stalePicture(_ link: WindowLink) -> some View {
        modifier(StalePictureModifier(link: link))
    }
}
