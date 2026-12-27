import AppKit
import SwiftUI

struct FlagsWindowRoot: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var state: FlagsWindowState
    var presses: LookPresses = .shared
    var onClose: () -> Void = {}

    var body: some View {
        FlagsView(client: client, state: state)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .overlay(alignment: .bottom) {
                LookHostToast(host: FlagsWindowController.look.name, presses: presses)
            }
            .background { LookEscapeKey { state.escape(close: onClose) } }
            .background(Look.canvas)
            .ignoresSafeArea()
    }
}

/// The one Flags window (feature flags, `docs/feature-flags.md`). The report
/// is fetched while it is on screen only; a close asks nothing and keeps the
/// words being typed.
@MainActor
final class FlagsWindowController: LookScaledWindowController {
    static let look = LookWindowStyle(name: "flags", title: "Flags",
                                      open: NSSize(width: 900, height: 640),
                                      least: NSSize(width: 760, height: 560), scaled: true)

    let state: FlagsWindowState

    init(client: DaemonClient, calls: FlagsCalls? = nil) {
        self.state = FlagsWindowState(calls: calls ?? .live(client))
        super.init(client: client, style: Self.look)
    }

    override func content() -> AnyView {
        AnyView(FlagsWindowRoot(client: client, state: state,
                                onClose: { [weak self] in self?.close() }))
    }

    func present(front: Bool = true) {
        state.resync(client.snapshot.flags)
        show(title: "Flags", front: front)
        state.visible = true
        Task { await state.loadReport() }
    }

    override func didClose() {
        state.visible = false
        state.dismissAsk()
    }

    override func windowDidMiniaturize(_ notification: System.Notification) {
        super.windowDidMiniaturize(notification)
        state.visible = false
    }

    override func windowDidDeminiaturize(_ notification: System.Notification) {
        super.windowDidDeminiaturize(notification)
        state.visible = true
        Task { await state.loadReport() }
    }
}
