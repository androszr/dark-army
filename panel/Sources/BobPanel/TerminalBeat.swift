import AppKit
import Combine
import SwiftUI

/// The panel's one voice for "the person is reading this session on the Mac"
/// (`panel_terminal`). The daemon keeps one session id and trusts it for
/// `FRONTMOST_TRUST_SECONDS`, so every terminal, and every chat under
/// `MissionFocusHeartbeat`, only says here that it is shown, used or gone;
/// this alone sends, at once on a change and every two seconds while
/// something is read (`docs/panel-window-contract.md`, *One voice*).
@MainActor
final class TerminalBeat {
    enum Kind: Equatable { case terminal, chat }

    struct Pane: Equatable {
        let id: UUID
        var session: String
        var kind: Kind
        /// `""` is the main window; else the session whose own window it is.
        var window: String
        /// The turn of its last use (caret or press); 0 is never.
        var used = 0
    }

    static let shared = TerminalBeat {
        Panel.send(action: "panel_terminal", value: $0)
    }

    /// How often the session is said again, so the daemon goes on trusting it.
    static let everyNanoseconds: UInt64 = 2_000_000_000

    private let send: (String) -> Void
    private(set) var panes: [Pane] = []
    /// The windows by how lately each had the keys, the latest first.
    private(set) var keys: [String] = [""]
    private(set) var said = ""
    private var turn = 0
    private var visible = false
    private var inGrace = false
    private var again: Task<Void, Never>?
    private var watching: Set<AnyCancellable> = []

    init(send: @escaping (String) -> Void) {
        self.send = send
    }

    /// The one session that is read, or `""`. The window with the keys first,
    /// then the one that had them last; in it the pane used last, and with
    /// none used a terminal before a chat.
    nonisolated static func stated(panes: [Pane], key: [String], visible: Bool,
                                   inGrace: Bool) -> String {
        guard visible, !inGrace else { return "" }
        let window = key.first { name in panes.contains { $0.window == name } }
            ?? panes.first?.window
        let here = panes.filter { $0.window == window && !$0.session.isEmpty }
        let best = here.max { a, b in
            if a.used != b.used { return a.used < b.used }
            return a.kind == .chat && b.kind == .terminal
        }
        return best?.session ?? ""
    }

    // MARK: what the panes say

    func shown(_ id: UUID, session: String, kind: Kind, window: String) {
        if let at = panes.firstIndex(where: { $0.id == id }) {
            panes[at].session = session
            panes[at].window = window
        } else {
            panes.append(Pane(id: id, session: session, kind: kind, window: window))
        }
        settle()
    }

    func used(_ id: UUID) {
        guard let at = panes.firstIndex(where: { $0.id == id }) else { return }
        turn += 1
        panes[at].used = turn
        settle()
    }

    /// The pane that takes over may arrive in the same pass, a moment later:
    /// a silence is said one turn of the run loop afterwards, and only if
    /// nothing came.
    func gone(_ id: UUID) {
        panes.removeAll { $0.id == id }
        settleSoon()
    }

    func key(_ window: String) {
        guard keys.first != window else { return }
        keys.removeAll { $0 == window }
        keys.insert(window, at: 0)
        settle()
    }

    func closed(_ window: String) {
        guard !window.isEmpty else { return }
        keys.removeAll { $0 == window }
        // Its panes are not waited for: a view that is let go late would leave
        // a closed window's session read, and its alerts silent.
        panes.removeAll { $0.window == window }
        settleSoon()
    }

    private func settleSoon() {
        if now.isEmpty {
            DispatchQueue.main.async { [weak self] in self?.settle() }
        } else {
            settle()
        }
    }

    /// Hidden, covered and back again: said at once.
    func note(visible: Bool? = nil, inGrace: Bool? = nil) {
        if let visible { self.visible = visible }
        if let inGrace { self.inGrace = inGrace }
        settle()
    }

    /// The app's own facts, once.
    func watch(_ client: DaemonClient) {
        guard watching.isEmpty else { return }
        client.$visible.removeDuplicates()
            .sink { [weak self] now in MainActor.assumeIsolated { self?.note(visible: now) } }
            .store(in: &watching)
        GraceCover.shared.$inGrace.removeDuplicates()
            .sink { [weak self] now in MainActor.assumeIsolated { self?.note(inGrace: now) } }
            .store(in: &watching)
    }

    // MARK: saying it

    private var now: String {
        Self.stated(panes: panes, key: keys, visible: visible, inGrace: inGrace)
    }

    private func settle() {
        let session = now
        guard session != said else { return }
        said = session
        send(session)
        again?.cancel()
        again = nil
        // Asleep while nothing is read: the daemon has been told so.
        guard !session.isEmpty else { return }
        again = Task { @MainActor [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: Self.everyNanoseconds)
                guard !Task.isCancelled, let self else { return }
                self.send(self.said)
            }
        }
    }
}

/// Which window a view stands in, for the beat: `""` is the main one.
private struct TerminalWindowNameKey: EnvironmentKey {
    static let defaultValue = ""
}

extension EnvironmentValues {
    var terminalWindowName: String {
        get { self[TerminalWindowNameKey.self] }
        set { self[TerminalWindowNameKey.self] = newValue }
    }
}

/// One pane's three words to the beat. `uses` steps on each use.
struct TellsTerminalBeat: ViewModifier {
    let session: String
    let kind: TerminalBeat.Kind
    let client: DaemonClient
    var uses = 0

    @State private var id = UUID()
    @Environment(\.terminalWindowName) private var window

    func body(content: Content) -> some View {
        content
            .onAppear {
                TerminalBeat.shared.watch(client)
                TerminalBeat.shared.shown(id, session: session, kind: kind, window: window)
            }
            .onChange(of: session) { _, now in
                TerminalBeat.shared.shown(id, session: now, kind: kind, window: window)
            }
            .onChange(of: uses) { _, _ in TerminalBeat.shared.used(id) }
            .onDisappear { TerminalBeat.shared.gone(id) }
    }
}
