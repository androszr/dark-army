import SwiftUI
import UserNotifications

/// Whether the page before iOS's own question is shown: only while iOS has
/// not been asked, and not after "Not now" for this pairing.
enum NotifyAskRule {
    /// The pairing's device id that said "Not now".
    static let declinedKey = "push.notNow"

    static func shows(status: UNAuthorizationStatus?, declinedFor: String?,
                      deviceId: String) -> Bool {
        status == .notDetermined && declinedFor != deviceId
    }
}

enum NotifyAskWords {
    static let title = "Know when an agent needs you"
    static let detail = "You get a notification when someone waits for your answer, "
        + "and a few about finished work and your Mac."
    static let turnOn = "Turn on notifications"
    static let notNow = "Not now"
}

/// A page of the new look that scrolls when the words outgrow the screen and
/// sits in the middle when they do not.
struct LookScrollPage<Content: View>: View {
    var centred = true
    @ViewBuilder var content: () -> Content

    var body: some View {
        GeometryReader { geometry in
            ScrollView {
                content()
                    .frame(maxWidth: .infinity)
                    .frame(minHeight: geometry.size.height,
                           alignment: centred ? .center : .top)
            }
        }
        .background(Look.canvas)
    }
}

/// Why notifications help, before the iPhone asks.
struct NotifyAskView: View {
    let turnOn: () -> Void
    let notNow: () -> Void

    var body: some View {
        LookScrollPage {
            LookEmptyPage(symbol: "bell.badge.fill", title: NotifyAskWords.title,
                          detail: NotifyAskWords.detail)
                .padding(.vertical, Look.Size.edge)
        }
        .safeAreaInset(edge: .bottom) {
            LookBarShell {
                VStack(spacing: 8) {
                    LookVerbButton(verb: LookVerb(id: "turn-on", title: NotifyAskWords.turnOn,
                                                  role: .main, action: turnOn), wide: true)
                        .accessibilityHint("The iPhone asks you next")
                    LookVerbButton(verb: LookVerb(id: "not-now", title: NotifyAskWords.notNow,
                                                  role: .plain, action: notNow), wide: true)
                }
            }
        }
        .background(Look.canvas)
    }
}
