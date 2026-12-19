import SwiftUI

/// The `panel_terminal` heartbeat for Mission Control while Comm draws it **as
/// a chat**: the same beat `TerminalPane.keepFocusStated` sends, so
/// `_panel_focused_sessions()` stays the one "is the person reading this
/// session on the Mac" fact whichever view Comm shows (`comm_chat` is on by
/// default). Without it `dark_army_open_setting` answered `not_showing` on
/// every Mac drawing the chat (`plans/2026-12-17-settings-by-asking-mission-control.md`,
/// *Risks*: "the fix is the heartbeat, never a second visibility source").
/// Applied only in `CommRail`'s chat branch; the terminal branch's pane beats
/// for itself, so at most one view states the session at a time.
struct MissionFocusHeartbeat: ViewModifier {
    let session: String
    @ObservedObject var client: DaemonClient
    @ObservedObject private var cover = GraceCover.shared

    func body(content: Content) -> some View {
        content
            .task(id: session) { await keepFocusStated() }
            .onDisappear {
                Panel.send(action: "panel_terminal", value: "")
            }
            .onChange(of: client.visible) { _, now in
                Panel.send(action: "panel_terminal",
                           value: GraceCover.stated(session: session, visible: now,
                                                    inGrace: cover.inGrace))
            }
            .onChange(of: cover.inGrace) { _, covered in
                Panel.send(action: "panel_terminal",
                           value: GraceCover.stated(session: session,
                                                    visible: client.visible,
                                                    inGrace: covered))
            }
    }

    /// `TerminalPane.keepFocusStated`'s loop: a beat every
    /// `TerminalPane.focusEveryNanoseconds` while the panel can be seen, asleep
    /// while it cannot or a cover's grace runs.
    private func keepFocusStated() async {
        while !Task.isCancelled {
            if cover.inGrace {
                for await covered in cover.$inGrace.values where !covered { break }
            } else if client.visible {
                Panel.send(action: "panel_terminal", value: session)
                try? await Task.sleep(nanoseconds: TerminalPane.focusEveryNanoseconds)
            } else {
                for await now in client.$visible.values where now { break }
            }
        }
    }
}
