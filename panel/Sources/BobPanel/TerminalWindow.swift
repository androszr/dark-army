import AppKit
import SwiftUI

enum TerminalWindowMetrics {
    static let minWidth: CGFloat = 480
    static let minHeight: CGFloat = 320
    static let width: CGFloat = 840
    static let height: CGFloat = 540
    static let most = 6
    static let full = "Six terminals already have their own window. Close one of them first."
}

/// Terminals in windows of their own (`docs/panel-window-contract.md`, *A
/// terminal in its own window*): the panel's process and its `DaemonClient`,
/// no second event reader, and never outliving the main window. One session
/// is drawn in one place, so whoever else would draw it asks `holds` first.
/// Closing such a window puts the tab back and ends nothing.
@MainActor
final class TerminalWindows: ObservableObject {
    static let shared = TerminalWindows()

    /// The sessions that have a window, in the order they got it.
    @Published private(set) var sessions: [String] = []
    /// The session whose window was closed last, for its tab to be shown.
    @Published private(set) var returned: String?

    private var windows: [String: TerminalWindowController] = [:]
    /// The last jump that brought a window forward, so an old one does not
    /// do it again when a page is opened later.
    private var jumped = 0

    var onOcclusionChange: (() -> Void)?
    var screenHint: (() -> NSScreen?)?
    /// Bring the main window forward, for *Open the report*.
    var onShowMain: (() -> Void)?
    /// The few window keys that mean the same with a terminal in front.
    var onCommand: ((WindowCommand) -> Void)?
    static let commands: Set<WindowCommand> = [.bigger, .smaller, .actualSize, .newTerminal]
    /// Tests keep every window off the screen.
    var ordersFront = true

    func holds(_ session: String) -> Bool { windows[session] != nil }

    /// Give a session its window, or say why not.
    func open(_ session: String, client: DaemonClient) -> String? {
        if windows[session] != nil {
            show(session)
            return nil
        }
        guard windows.count < TerminalWindowMetrics.most else { return TerminalWindowMetrics.full }
        returned = nil
        let controller = TerminalWindowController(session: session, client: client, owner: self)
        windows[session] = controller
        sessions.append(session)
        controller.place(on: screenHint?(), step: windows.count - 1)
        if ordersFront { controller.present() }
        return nil
    }

    func show(_ session: String) {
        guard ordersFront else { return }
        windows[session]?.present()
    }

    /// A jump to an agent whose terminal is here.
    func jump(_ session: String, request: Int) {
        guard request != jumped else { return }
        jumped = request
        show(session)
    }

    func owner(of window: NSWindow?) -> TerminalWindowController? {
        guard let window else { return nil }
        return windows.values.first { $0.window === window || window.parent === $0.window }
    }

    func window(_ session: String) -> NSWindow? { windows[session]?.window }

    var isVisiblyOnScreen: Bool {
        windows.values.contains { $0.isVisiblyOnScreen }
    }

    func forceClose() {
        for controller in Array(windows.values) { controller.window.close() }
    }

    func applyScale(_ percent: Int) {
        for controller in windows.values { controller.applyScale(percent) }
    }

    fileprivate func closed(_ session: String) {
        guard let controller = windows.removeValue(forKey: session) else { return }
        // It is still closing: it goes once AppKit is done with it.
        DispatchQueue.main.async { withExtendedLifetime(controller) {} }
        sessions.removeAll { $0 == session }
        returned = session
        TerminalBeat.shared.closed(session)
        onOcclusionChange?()
    }
}

@MainActor
final class TerminalWindowController: NSObject, NSWindowDelegate {
    let session: String
    let window: NSWindow
    /// ⇧⌘W and the ended row ask here, at the window's own question.
    let desk = TerminalTabDesk()
    private weak var owner: TerminalWindows?
    private let client: DaemonClient
    private let scaleHost: ScaleHostView

    init(session: String, client: DaemonClient, owner: TerminalWindows) {
        self.session = session
        self.client = client
        self.owner = owner
        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: TerminalWindowMetrics.width,
                                height: TerminalWindowMetrics.height),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered, defer: false)
        let hosting = NSHostingView(
            rootView: TerminalWindowRoot(session: session, client: client, desk: desk)
                .signalLook(client))
        scaleHost = ScaleHostView(hosting: hosting)
        super.init()
        window.identifier = NSUserInterfaceItemIdentifier("dark-army-terminal")
        window.contentView = scaleHost
        window.delegate = self
        window.level = .normal
        window.isReleasedWhenClosed = false
        window.title = Self.title(session, client: client)
        window.backgroundColor = Theme.nsBg
        window.isOpaque = true
        window.collectionBehavior = [.moveToActiveSpace]
        window.appearance = NSAppearance(named: .darkAqua)
        applyScale(client.context.settings.panelScale)
    }

    private static func title(_ session: String, client: DaemonClient) -> String {
        let name = PanelPlacement.terminalTabNames()[session] ?? ""
        guard let agent = client.snapshot.agents.row(session: session)?.0 else { return "Terminal" }
        return TerminalTabWords.label(custom: name, nickname: agent.nickname,
                                      title: agent.cardTitle.isEmpty ? agent.project
                                          : agent.cardTitle)
    }

    func place(on screen: NSScreen?, step: Int) {
        guard let screen = screen ?? NSScreen.main else { return }
        let visible = screen.visibleFrame
        let factor = PanelScale.factor(client.context.settings.panelScale)
        let size = NSSize(width: TerminalWindowMetrics.width * factor,
                          height: TerminalWindowMetrics.height * factor)
        // Each a little lower and to the right, so none hides another.
        let shift = CGFloat(step) * 24
        let frame = NSRect(x: (visible.midX - size.width / 2 + shift).rounded(),
                           y: (visible.midY - size.height / 2 - shift).rounded(),
                           width: size.width, height: size.height)
        window.setFrame(PanelPlacement.clamped(frame, to: visible, scale: factor),
                        display: false)
    }

    func present() {
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
    }

    var isVisiblyOnScreen: Bool {
        window.isVisible && window.occlusionState.contains(.visible)
    }

    func applyScale(_ percent: Int) {
        let factor = PanelScale.factor(percent)
        scaleHost.factor = factor
        let wanted = NSSize(width: TerminalWindowMetrics.minWidth * factor,
                            height: TerminalWindowMetrics.minHeight * factor)
        let visible = (window.screen ?? NSScreen.main)?.visibleFrame.size ?? wanted
        window.contentMinSize = PanelScale.cappedContentMinSize(wanted, visible: visible)
    }

    /// A key pressed with this window in front. Its terminal types as the main
    /// window's does; ⇧⌘W asks here; the main window hears the text size and
    /// New Terminal, nothing else.
    func key(_ event: NSEvent, typed: (NSEvent, NSWindow) -> NSEvent?) -> NSEvent? {
        // The question's own keys.
        if desk.question != nil || (event.window ?? window) !== window { return event }
        let flags = event.modifierFlags
        let command = WindowCommands.command(
            keyCode: event.keyCode, characters: event.charactersIgnoringModifiers,
            command: flags.contains(.command), option: flags.contains(.option),
            control: flags.contains(.control), shift: flags.contains(.shift))
        if command == .closeTerminal {
            desk.requestCloseByKey()
            return nil
        }
        if let command, TerminalWindows.commands.contains(command) {
            owner?.onCommand?(command)
            return nil
        }
        if TerminalFocus.holdsCaret(window) { return typed(event, window) }
        return command == nil ? event : nil
    }

    func windowDidBecomeKey(_ notification: System.Notification) {
        _ = notification
        TerminalBeat.shared.key(session)
    }

    func windowWillClose(_ notification: System.Notification) {
        _ = notification
        // The view goes with the window, so its stream ends before the tab
        // draws the same terminal again.
        window.contentView = nil
        owner?.closed(session)
    }

    func windowDidChangeOcclusionState(_ notification: System.Notification) {
        _ = notification
        owner?.onOcclusionChange?()
    }

    func windowDidMiniaturize(_ notification: System.Notification) {
        _ = notification
        owner?.onOcclusionChange?()
    }

    func windowDidDeminiaturize(_ notification: System.Notification) {
        _ = notification
        owner?.onOcclusionChange?()
    }
}

/// *Close terminal* where one session's terminal is drawn by itself: a window
/// of its own, an agent's page. The row is read again by session id at every
/// press, so a press acts on that session and no other.
@MainActor
struct TerminalCloser {
    let session: String
    let client: DaemonClient
    let desk: TerminalTabDesk
    let actions: RowActions

    private var facts: TerminalCloseFacts? {
        guard let agent = client.snapshot.agents.row(session: session)?.0 else { return nil }
        return TerminalCloseFacts(
            agent: agent, card: TerminalCloseRule.card(for: session, on: client.snapshot.board),
            permissionOpen: client.snapshot.permissions.contains { $0.sessionId == session },
            name: name(agent),
            busy: actions.isWrappingUp(agent) || actions.isStopping(agent),
            ended: desk.ended.contains(session))
    }

    func name(_ agent: Agent) -> String {
        TerminalTabWords.who(custom: PanelPlacement.terminalTabNames()[session] ?? "",
                             nickname: agent.nickname,
                             title: agent.cardTitle.isEmpty ? agent.project : agent.cardTitle)
    }

    var question: Binding<LookAsk?> {
        let asked = desk.question
        return Binding(get: {
            guard let asked, asked.tabId == session, desk.question == asked else { return nil }
            return LookAsk(id: "\(asked.tabId)#\(asked.generation)",
                           title: asked.words.title, detail: asked.words.detail,
                           act: asked.words.verb, keep: TerminalCloseRule.keep,
                           perform: { confirm(asked) })
        }, set: { value in
            if value == nil, let asked, desk.question == asked { desk.question = nil }
        })
    }

    func press(byKey: Bool) {
        desk.press(session, byKey: byKey, facts: facts) {
            actions.closeTerminal($0, client: client)
        }
    }

    private func confirm(_ asked: TerminalTabQuestion) {
        desk.confirm(asked, name: asked.name, read: { facts }) { agent, ask in
            if asked.byKey { PanelUsage.shared.stamp(.key) }
            if case .stop = ask {
                actions.stopNow(agent, client: client)
            } else {
                actions.closeTerminal(agent, client: client)
            }
        }
    }
}

/// The window's one view: the terminal in its frame, the question whether to
/// close it, and the daemon's words where it refused.
struct TerminalWindowRoot: View {
    let session: String
    @ObservedObject var client: DaemonClient
    @ObservedObject var desk: TerminalTabDesk
    @StateObject private var actions = RowActions()

    private var row: Agent? { client.snapshot.agents.row(session: session)?.0 }

    private var closer: TerminalCloser {
        TerminalCloser(session: session, client: client, desk: desk, actions: actions)
    }

    private var refusal: String {
        if let words = desk.refusal?.words { return words }
        return desk.closedHere[session] == nil ? "" : actions.refusals[session] ?? ""
    }

    var body: some View {
        VStack(spacing: 0) {
            if let agent = row {
                if !refusal.isEmpty {
                    LookRefused(words: refusal)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 6)
                }
                TerminalPane(agent: agent, client: client, name: closer.name(agent), asks: true,
                             onEnded: { desk.note(session, ended: $0) },
                             onClose: { closer.press(byKey: false) },
                             onReport: {
                                 TerminalWindows.shared.onShowMain?()
                                 NotificationCenter.default.post(name: .panelShowSession,
                                                                 object: session)
                             })
            } else {
                LookLoading("Waiting for this terminal")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .lookAsk(closer.question)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Look.canvas)
        .environment(\.terminalWindowName, session)
        .preferredColorScheme(.dark)
        .onChange(of: gone) { _, now in
            if now { TerminalWindows.shared.window(session)?.close() }
        }
        .onChange(of: desk.keyRequest) { _, _ in closer.press(byKey: true) }
    }

    /// The daemon answers and no longer lists the session.
    private var gone: Bool {
        row == nil && client.link == .live
    }
}

/// What stands where a terminal would be drawn while a window holds it.
struct TerminalElsewhere: View {
    let session: String

    var body: some View {
        LookEmptyPage(symbol: "macwindow", title: "This terminal is in its own window",
                      detail: "It goes on working there. Close that window to bring it back here.",
                      verb: LookVerb(id: "show_window", title: "Show the window",
                                     role: .main) {
                          TerminalWindows.shared.show(session)
                      })
            .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}
