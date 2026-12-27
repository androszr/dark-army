import Foundation
import SwiftUI

// The list and the way into it for what stands outside the window: the
// strip's menu and the Dock's (`docs/panel-window-contract.md`, *The strip's
// menu*).

extension Foundation.Notification.Name {
    /// Show the window on the Needs you entry in `object`, `""` for the list.
    static let panelOpenNeed = Foundation.Notification.Name("bob.panelOpenNeed")
    /// Show the window with the limits open.
    static let panelOpenLimits = Foundation.Notification.Name("bob.panelOpenLimits")
}

extension NeedsYou {
    /// The list as one snapshot says it: no dwell, no local presses.
    static func waiting(in snapshot: Snapshot, now: Double) -> NeedsYou {
        build(rows: rows(agents: snapshot.agents, notified: snapshot.notifications,
                         prompts: snapshot.permissions, answered: [],
                         mission: snapshot.mission),
              prompts: snapshot.permissions, cards: snapshot.board.cards, now: now,
              acks: snapshot.inbox.available ? snapshot.inbox.acks : [],
              fleet: snapshot.agents, review: snapshot.review,
              trips: snapshot.board.mergeTrips,
              proposals: snapshot.settingAsks.proposals, section: snapshot.needsYou)
    }
}

@MainActor
enum NeedsYouDoor {
    /// Shows the window on this entry; on Needs you when `id` is nil or gone.
    static func open(_ id: String?) {
        NotificationCenter.default.post(name: .panelOpenNeed, object: id ?? "")
    }
}

/// The window's half of the door, in a modifier of its own: `PanelView`'s
/// chain is as long as the compiler takes.
struct NeedAskedSync: ViewModifier {
    let live: Bool
    let asked: (String) -> Void
    let sync: () -> Void

    func body(content: Content) -> some View {
        content
            .onReceive(NotificationCenter.default.publisher(for: .panelOpenNeed)) { note in
                asked(note.object as? String ?? "")
            }
            .onChange(of: live) { _, now in if now { sync() } }
    }
}
