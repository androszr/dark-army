import SwiftUI

/// The chat of a standing agent counts as read while it is drawn, as a
/// terminal does, so `_panel_focused_sessions()` stays the one "is the person
/// reading this session on the Mac" fact whichever view is shown. Without it
/// `dark_army_open_setting` answered `not_showing` on every Mac drawing the
/// chat. It sends nothing itself: `TerminalBeat` is the one sender, and a
/// press or the caret in the chat makes it the pane used last.
struct MissionFocusHeartbeat: ViewModifier {
    let session: String
    let client: DaemonClient

    @State private var uses = 0
    @State private var over = false

    func body(content: Content) -> some View {
        content
            .onHover { over = $0 }
            .simultaneousGesture(TapGesture().onEnded { uses += 1 })
            // The caret came to a message field with the pointer here: this
            // chat's field, since each chat has one.
            .onReceive(MessageFieldFocus.shared.changed) { _ in
                if over, MessageFieldFocus.shared.active { uses += 1 }
            }
            .modifier(TellsTerminalBeat(session: session, kind: .chat, client: client,
                                        uses: uses))
    }
}
