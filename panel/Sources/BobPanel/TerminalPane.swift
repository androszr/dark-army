import AppKit
import Combine
import SwiftUI
import SwiftTerm

/// A real terminal attached to the pty Dark Army hosts for a board-dispatched
/// session. **SwiftTerm is the emulator and the view**: it owns scrollback,
/// selection, colour, and the keyboard. This file opens **one stream** to
/// the daemon per pane (`TerminalStreamConnection`) and feeds SwiftTerm
/// straight from it — never through `@State`, where two chunks landing in
/// one run-loop pass coalesced into the last one and the picture tore.
/// Keys go up the same socket, in order; nothing is polled.
///
/// The first bytes down are the daemon emulator's own drawing of the
/// screen (`Screen.paint()`), scrollback included, so attaching to a
/// running session starts clean rather than mid-escape-sequence in the
/// ring. SwiftTerm is the one owner of the pty's size: `sizeChanged`,
/// debounced, is the only resize sent. Nothing here is a `GeometryReader`.
struct TerminalPane: View {
    let agent: Agent
    @ObservedObject var client: DaemonClient
    var cols: Int = PanelMetrics.terminalCols
    var rows: Int = PanelMetrics.terminalRows
    /// The person's own name for the tab, `""` for the agent's.
    var name = ""
    /// A waiting question stands over the foot.
    var asks = false
    var onInputFocus: (Bool) -> Void = { _ in }
    var onTerminalFocus: (Bool) -> Void = { _ in }
    var onAskHold: (Bool) -> Void = { _ in }
    /// Whether the session on show has ended; false again where it is live.
    var onEnded: (Bool) -> Void = { _ in }
    /// The ended row's two ways on, each only where the host has it.
    var onClose: (() -> Void)?
    var onReport: (() -> Void)?

    @State private var title = ""
    @State private var note = ""
    @State private var link: TerminalFrameFacts.Link = .connecting
    @State private var caret = false
    /// The caret came: the beat's use. A caret the pane took by itself folds
    /// no question, so presses and typed keys are counted apart.
    @State private var uses = 0
    @State private var presses = 0
    @State private var handle = TerminalHandle()
    @State private var ptySize: PtySize
    /// Reduce Motion: the cyber cursor is a still green block with a glow.
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// Which window this stands in: `""` is the main one.
    @Environment(\.terminalWindowName) private var windowName
    /// The panel is covered and the stream's grace is running.
    @ObservedObject private var cover = GraceCover.shared
    /// One session is drawn in one place.
    @ObservedObject private var windows = TerminalWindows.shared

    init(agent: Agent, client: DaemonClient,
         cols: Int = PanelMetrics.terminalCols,
         rows: Int = PanelMetrics.terminalRows,
         name: String = "", asks: Bool = false,
         onInputFocus: @escaping (Bool) -> Void = { _ in },
         onTerminalFocus: @escaping (Bool) -> Void = { _ in },
         onAskHold: @escaping (Bool) -> Void = { _ in },
         onEnded: @escaping (Bool) -> Void = { _ in },
         onClose: (() -> Void)? = nil, onReport: (() -> Void)? = nil) {
        self.agent = agent
        _client = ObservedObject(wrappedValue: client)
        self.cols = cols
        self.rows = rows
        self.name = name
        self.asks = asks
        self.onInputFocus = onInputFocus
        self.onTerminalFocus = onTerminalFocus
        self.onAskHold = onAskHold
        self.onEnded = onEnded
        self.onClose = onClose
        self.onReport = onReport
        _ptySize = State(initialValue: PtySize(cols: cols, rows: rows))
    }

    var body: some View {
        if windowName != agent.sessionId, windows.sessions.contains(agent.sessionId) {
            TerminalElsewhere(session: agent.sessionId)
        } else {
            framed
        }
    }

    private var ask: Ask? {
        asks ? AskModel.ask(session: agent.sessionId, in: client.snapshot) : nil
    }

    private var facts: TerminalFrameFacts {
        let own = agent.nickname.isEmpty ? String(agent.sessionId.prefix(8)) : agent.nickname
        return TerminalFrameFacts(
            name: name.isEmpty ? own : name, project: agent.project, card: agent.cardTitle,
            branch: agent.branch, link: link,
            help: TerminalFrameFacts.size(cols: ptySize.cols, rows: ptySize.rows, title: title),
            note: note)
    }

    private var framed: some View {
        let ask = self.ask
        return TerminalFrameView(
            facts: facts, session: agent.sessionId, caret: caret, uses: presses, queue: agent.messageQueue, ask: ask,
            parts: AgentAskView.parts(of: agent, ask: ask),
            onCaret: { handle.take() }, onLetGo: { handle.letGo() },
            onBack: { handle.back() }, nowhere: { handle.nowhere },
            onNobody: { handle.nobody($0) },
            onHold: {
                handle.hold($0)
                onAskHold($0)
            },
            onField: onInputFocus,
            onClose: onClose,
            onReport: agent.workReport == nil ? nil : onReport) {
            NativeTerminalHost(
                session: agent.sessionId,
                client: client,
                cyberEnabled: client.context.settings.cyberCursor,
                reduceMotion: reduceMotion,
                bucket: client.snapshot.agents.row(session: agent.sessionId)?.1,
                covered: cover.inGrace,
                folder: agent.cwd,
                handle: handle,
                onSize: { c, r in
                    ptySize.cols = c
                    ptySize.rows = r
                },
                onTitle: { title = $0 },
                onNote: { note = $0 },
                onExit: {
                    link = .ended
                    onEnded(true)
                },
                onFocus: { focused in
                    caret = focused
                    if focused { uses += 1 }
                    onInputFocus(focused)
                    onTerminalFocus(focused)
                },
                onLink: { up in
                    guard link != .ended else { return }
                    link = up ? .live : .reconnecting
                    if up { onEnded(false) }
                },
                onUse: { presses += 1 })
            .background(TerminalLook.background)
            // A terminal stays dark, whatever the app is.
            .environment(\.colorScheme, .dark)
        }
        .modifier(TellsTerminalBeat(session: agent.sessionId, kind: .terminal, client: client,
                                    uses: uses + presses))
        .onChange(of: agent.sessionId) { _, _ in
            title = ""
            note = ""
            link = .connecting
        }
        .onDisappear {
            onTerminalFocus(false)
            onInputFocus(false)
        }
    }
}

/// The colours and the face of the pane, matched to the editor's own
/// terminal (VS Code's Dark Modern) rather than pure white on pure black:
/// the same agent looked a different, harsher thing here than in the
/// window next door.
enum TerminalLook {
    static let backgroundHex: UInt32 = 0x1f1f1f
    static let foregroundHex: UInt32 = 0xcccccc
    static let background = Color(red: 0x1f / 255.0, green: 0x1f / 255.0, blue: 0x1f / 255.0)
    static let backgroundNS = nsColor(backgroundHex)
    static let foregroundNS = nsColor(foregroundHex)
    static let fontName = "Menlo"
    static let fontSize: CGFloat = 12

    /// The 16 ANSI colours, in SwiftTerm's order: the 8 normal then the 8
    /// bright.
    static let ansiHex: [UInt32] = [
        0x000000, 0xcd3131, 0x0dbc79, 0xe5e510, 0x2472c8, 0xbc3fbc, 0x11a8cd, 0xe5e5e5,
        0x666666, 0xf14c4c, 0x23d18b, 0xf5f543, 0x3b8eea, 0xd670d6, 0x29b8db, 0xe5e5e5,
    ]

    static func nsColor(_ hex: UInt32) -> NSColor {
        NSColor(srgbRed: CGFloat((hex >> 16) & 0xff) / 255.0,
                green: CGFloat((hex >> 8) & 0xff) / 255.0,
                blue: CGFloat(hex & 0xff) / 255.0, alpha: 1)
    }

    static func terminalColor(_ hex: UInt32) -> SwiftTerm.Color {
        SwiftTerm.Color(red: UInt16((hex >> 16) & 0xff) * 257,
                        green: UInt16((hex >> 8) & 0xff) * 257,
                        blue: UInt16(hex & 0xff) * 257)
    }

    /// One letter's box, as SwiftTerm works it out (`computeFontDimensions`).
    static func cell(scale: CGFloat) -> CGSize {
        let font = font
        let scale = max(scale, 1)
        let width = font.advancement(forGlyph: font.glyph(withName: "W")).width
        let height = ceil(font.ascender - font.descender + font.leading)
        return CGSize(width: max(1, (width * scale).rounded() / scale), height: max(1, height))
    }

    static var font: NSFont {
        NSFont(name: fontName, size: fontSize)
            ?? NSFont.monospacedSystemFont(ofSize: fontSize, weight: .regular)
    }

    /// The caret: the cyber cursor's green when the switch is on, the
    /// foreground's pale block as before when it is off. Kept apart from
    /// `apply(to:)` so that call, and the pins on it, stay as they are.
    static func applyCaret(to view: TerminalView, cyber: Bool) {
        view.caretColor = cyber ? CyberLook.cursor : foregroundNS
    }

    static func apply(to view: TerminalView) {
        view.nativeForegroundColor = foregroundNS
        view.nativeBackgroundColor = backgroundNS
        view.caretColor = foregroundNS
        view.installColors(ansiHex.map(terminalColor))
        view.font = font
        // **The wheel has to reach the application.** SwiftTerm decides
        // what a wheel event means from three facts: whether reporting is
        // allowed, whether the alternate screen is up, and DECSET 1007
        // (alternate scroll, default on). Claude Code runs in the
        // alternate screen with `?1000;1002;1003;1006h` set — the
        // daemon's paint replays every one of them — so with reporting
        // *off* the wheel fell through to the alternate-scroll rung and
        // was typed at the agent as **Up/Down arrow keys**, one per line
        // of the gesture. A flick walked the background-agent list, or
        // the prompt history, or whatever widget held the caret, and only
        // looked like scrolling where that widget happened to scroll.
        // The alternate buffer has no scrollback of ours to move, so
        // there was never a local answer to give.
        //
        // Reporting on is what every other terminal does and it is the
        // only thing that scrolls this pane. The cost is the same one
        // Terminal.app and VS Code charge: while an application is
        // tracking the mouse, a plain drag is the application's, and
        // **Shift** is what selects text (`shiftBypassesMouseReporting`).
        // Pointer *motion* under `?1003h` was never gated by this flag —
        // SwiftTerm's `mouseMoved` consults the mode alone — so nothing
        // here changes how much of that travels.
        view.allowMouseReporting = true
        // **Option composes characters; it is not Meta.** SwiftTerm defaults
        // this to true and sends ESC+char for every Option press, so a Polish
        // or German layout could not type its own letters here — ⌥A produced
        // an escape sequence rather than `ą`. VS Code's
        // `terminal.integrated.macOptionIsMeta` defaults to false and
        // Terminal.app composes by default; this pane matches them. The four
        // things Meta gave — ⌥←, ⌥→, ⌥⌫ and ⌥⏎ — are restored by name in
        // `TerminalKeys.verdict`, so nothing is lost by the change. It also
        // takes away SwiftTerm's hidden ⌘⌥O toggle for this flag, which
        // `TerminalKeys` consumes as `.nobody` so it can never fire by
        // accident.
        view.optionAsMetaKey = false
    }
}

/// The pane's own `TerminalView`, for the one thing AppKit will not do by
/// itself: **a click on a plain `NSView` does not make it first responder**.
/// SwiftTerm's `mouseDown` never calls `makeFirstResponder`, so once the
/// caret left the pane — which dictation's modifier monitor used to do on
/// every Shift — clicking the black screen did not bring it back, and only
/// switching sessions or leaving and re-entering the Terminal tab did.
///
/// `keyDown` is `public`, not `open`, and is deliberately **not** overridden:
/// the panel's local `NSEvent` monitor is the seam we own.
final class PaneTerminalView: TerminalView {
    /// The cyber cursor's layer; kept above every subview SwiftTerm adds.
    weak var cyberOverlay: CyberCursorOverlay?
    /// The session's working folder (the agent row's `cwd`, verbatim): a
    /// dropped file inside it is typed relative (`TerminalDrop.named`).
    /// Empty until the row lands, and every path then stays as it is.
    var dropFolder = ""
    /// A mouse press in the terminal: somebody uses it.
    var onPress: () -> Void = {}
    /// The question over the pane has the keyboard.
    var askHolds = false

    override func didAddSubview(_ subview: NSView) {
        super.didAddSubview(subview)
        if subview !== cyberOverlay { cyberOverlay?.raise() }
    }

    override func mouseDown(with event: NSEvent) {
        // Before `super`: with mouse reporting on, a click inside an
        // application that tracks the mouse is forwarded as a report and
        // returns early, and that click must still take the caret.
        window?.makeFirstResponder(self)
        TerminalFocus.quiet(false)
        onPress()
        super.mouseDown(with: event)
    }

    // A file dragged from Finder types its path (`TerminalDrop`).
    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        let board = sender.draggingPasteboard
        // Picture data is only *looked at* here; it is written to a file on
        // the drop itself, never on the hover.
        if Self.dropText(board, folder: dropFolder) != nil { return .copy }
        return board.availableType(from: [.png, .tiff]) == nil ? [] : .copy
    }

    override func draggingUpdated(_ sender: NSDraggingInfo) -> NSDragOperation {
        draggingEntered(sender)
    }

    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        // Only the drop itself copies a file out of a guarded folder; the
        // hover above asks without staging anything.
        guard let text = Self.dropText(sender.draggingPasteboard, folder: dropFolder,
                                       staging: true)
        else { return false }
        // A drop never presses Enter: a line break the program would read
        // as Enter, or an escape, and nothing is typed at all.
        let bracketed = getTerminal().bracketedPasteMode
        guard let bytes = TerminalDrop.bytes(text, bracketed: bracketed) else { return false }
        window?.makeKeyAndOrderFront(nil)
        window?.makeFirstResponder(self)
        send(data: bytes[...])
        return true
    }

    private static func dropText(_ board: NSPasteboard, folder: String,
                                 staging: Bool = false) -> String? {
        let urls = board.readObjects(
            forClasses: [NSURL.self],
            options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? []
        var paths = urls.map(\.path)
        if staging {
            paths = TerminalDrop.typedPaths(
                paths, home: NSHomeDirectory(),
                inProject: { TerminalDrop.inProject($0, home: NSHomeDirectory()) },
                stage: { TerminalDrop.stage($0) },
                folder: folder)
        }
        // A picture with no file behind it (out of a browser or a preview
        // window) is written as a PNG among the drop copies — on the drop
        // only, swept like them — and typed by its full path, so a Claude
        // session attaches it.
        if paths.isEmpty, staging,
           let data = board.data(forType: .png) ?? board.data(forType: .tiff),
           let path = TerminalDrop.stageImage(data) {
            paths = [path]
        }
        return TerminalDrop.text(paths: paths,
                                 string: board.string(forType: .string))
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        registerForDraggedTypes(TerminalDrop.types)
        guard let window, window.isKeyWindow else { return }
        guard TerminalKeys.claimsCaret(
            paneAttached: true,
            windowIsKey: true,
            currentIsTerminal: window.firstResponder === self,
            currentIsEditable: DictationFocus.isEditing(window),
            askHolds: askHolds) else { return }
        window.makeFirstResponder(self)
    }
}

/// A refusal has to outlive the pane's own reconnect. The stream closes
/// behind an `E` frame and the pane reopens a second later, and an open
/// that cleared the note unconditionally would blink the sentence once a
/// second forever. Held until real screen bytes arrive. Three pure rules:
/// `refused` returns the sentence and records it **only while this
/// connection has shown no screen bytes** — a refusal that follows a `D`
/// frame (a refused keystroke on a printing agent) is drawn as before and
/// never held, or the very next `D` would erase it as a blink; `opened`
/// starts a connection (no bytes seen yet) and returns whatever is held
/// (`""` when nothing is); `received` marks bytes seen and returns `""`
/// exactly once after a held refusal and `nil` thereafter, so the note is
/// cleared on the first `D` frame and the pane is not told to redraw on
/// every later one.
struct TerminalNoteHold: Equatable {
    private(set) var held = ""
    private(set) var sawData = false

    mutating func refused(_ detail: String) -> String {
        if !sawData { held = detail }
        return detail
    }

    mutating func opened() -> String {
        sawData = false
        return held
    }

    mutating func received() -> String? {
        sawData = true
        guard !held.isEmpty else { return nil }
        held = ""
        return ""
    }
}

/// Whether the panel is covered while the stream's `OcclusionGrace` wait
/// runs — the one thing `client.visible` cannot say during those seconds,
/// because the gate deliberately stays open through them. **Not a second
/// visibility flag on `DaemonClient`**: it gates no stream and no snapshot;
/// only `TerminalBeat` and the panes read it, so the
/// daemon's alert suppression (`_panel_focused_sessions`) stops trusting a
/// covered pane at the cover, exactly as before the grace. Written only by
/// the app delegate: `note` on every occlusion verdict, `clear` when the
/// wait is cancelled or settles.
@MainActor
final class GraceCover: ObservableObject {
    static let shared = GraceCover()

    @Published private(set) var inGrace = false

    func note(_ verdict: OcclusionGrace.Verdict) {
        switch verdict {
        case .open: inGrace = false
        case .armed: inGrace = true
        case .unchanged: break
        }
    }

    func clear() { inGrace = false }
}

/// What a hidden pane does with the pty bytes nobody can see: **hold them,
/// in order, and replay them on the visible edge** — SwiftTerm is fed on
/// main, and feeding a screen under a cover is main-thread work for no
/// reader. Bounded: a hold that would pass `capBytes` flips `overflowed`,
/// empties the store and drops every later hold, because a partial replay
/// leaves the emulator mid-escape-sequence. Two pure rules: `hold` appends
/// (or, past the cap, overflows); `drain` returns `.bytes` with everything
/// held, `.nothing` when empty, and `.repaint` exactly once after an
/// overflow — the pane then reopens its stream and the daemon's
/// `Screen.paint()` redraws the whole picture. Either way the buffer is
/// clean after a drain.
struct HiddenTerminalBuffer: Equatable {
    static let capBytes = 1 << 20

    private(set) var held = Data()
    private(set) var overflowed = false

    enum Drain: Equatable {
        case nothing
        case bytes(Data)
        case repaint
    }

    mutating func hold(_ chunk: Data) {
        guard !overflowed else { return }
        if held.count + chunk.count > Self.capBytes {
            overflowed = true
            held = Data()
            return
        }
        held.append(chunk)
    }

    mutating func drain() -> Drain {
        if overflowed {
            overflowed = false
            held = Data()
            return .repaint
        }
        guard !held.isEmpty else { return .nothing }
        let out = held
        held = Data()
        return .bytes(out)
    }
}

/// AppKit terminal view on SwiftTerm, fed by the stream's coordinator.
struct NativeTerminalHost: NSViewRepresentable {
    var session: String
    var client: DaemonClient
    var cyberEnabled = true
    var reduceMotion = false
    var bucket: String?
    var covered = false
    /// The session's working folder, handed to the view for drops.
    var folder = ""
    var handle: TerminalHandle?
    var onSize: (Int, Int) -> Void
    var onTitle: (String) -> Void
    var onNote: (String) -> Void
    var onExit: () -> Void
    var onFocus: (Bool) -> Void
    /// The stream shows this session, or was lost and is asked for again.
    var onLink: (Bool) -> Void = { _ in }
    /// A mouse press or a typed key.
    var onUse: () -> Void = {}

    func makeCoordinator() -> Coordinator {
        Coordinator(client: client, onSize: onSize, onTitle: onTitle,
                    onNote: onNote, onExit: onExit, onFocus: onFocus)
    }

    func makeNSView(context: Context) -> TerminalView {
        let view = PaneTerminalView(frame: .zero)
        view.dropFolder = folder
        let coordinator = context.coordinator
        coordinator.onLink = onLink
        coordinator.onUse = onUse
        view.onPress = { [weak coordinator] in coordinator?.onUse() }
        handle?.view = view
        view.terminalDelegate = context.coordinator
        TerminalLook.apply(to: view)
        context.coordinator.view = view
        let overlay = CyberCursorOverlay(frame: view.bounds)
        overlay.attach(to: view)
        view.cyberOverlay = overlay
        context.coordinator.overlay = overlay
        context.coordinator.cyberEnabled = cyberEnabled
        overlay.setEnabled(cyberEnabled)
        overlay.setReduced(reduceMotion)
        overlay.setVisible(MainActor.assumeIsolated({ client.visible }) && !covered)
        context.coordinator.attach(session: session)
        context.coordinator.startFocusWatch()
        // The caret is claimed by `PaneTerminalView.viewDidMoveToWindow`,
        // which runs when the view actually has one — the old
        // `DispatchQueue.main.async` here raced SwiftUI's own focus work and
        // did nothing durable if the window was not yet key.
        return view
    }

    func updateNSView(_ view: TerminalView, context: Context) {
        (view as? PaneTerminalView)?.dropFolder = folder
        context.coordinator.onSize = onSize
        context.coordinator.onTitle = onTitle
        context.coordinator.onNote = onNote
        context.coordinator.onExit = onExit
        context.coordinator.onFocus = onFocus
        context.coordinator.onLink = onLink
        context.coordinator.onUse = onUse
        handle?.view = view
        if context.coordinator.session != session {
            context.coordinator.attach(session: session)
            DispatchQueue.main.async { view.window?.makeFirstResponder(view) }
        }
        context.coordinator.updateCyber(enabled: cyberEnabled, reduced: reduceMotion,
                                        bucket: bucket, covered: covered)
    }

    static func dismantleNSView(_ view: TerminalView, coordinator: Coordinator) {
        coordinator.shutdown()
    }

    final class Coordinator: NSObject, TerminalViewDelegate {
        var onSize: (Int, Int) -> Void
        var onTitle: (String) -> Void
        var onNote: (String) -> Void
        var onExit: () -> Void
        var onFocus: (Bool) -> Void
        var onLink: (Bool) -> Void = { _ in }
        var onUse: () -> Void = {}
        /// What was last said to `onLink`, so a chunk of output says nothing.
        private var linked: Bool?
        weak var view: TerminalView?
        private(set) var session = ""

        private let client: DaemonClient
        private var stream: TerminalStreamConnection?
        private var generation = 0
        private var exited = false
        private var closed = false
        private var reconnect: DispatchWorkItem?
        private var resize: DispatchWorkItem?
        private var lastSize: (Int, Int) = (0, 0)
        private var reportedFocus = false
        private var focusTimer: Timer?
        private var keyWindowObserver: Any?
        /// The refusal held across a reconnect; main-thread state, read
        /// and written only inside the stream callbacks' main hops.
        private var note = TerminalNoteHold()
        /// Pty bytes that arrived while the panel could not be seen,
        /// replayed on the visible edge (`releaseHidden`). Main-thread
        /// state, like `note`.
        private var hidden = HiddenTerminalBuffer()
        /// The visible-edge watch on `client.$visible`, installed with the
        /// focus watch and cancelled in `shutdown()`.
        private var visibleWatch: AnyCancellable?
        /// The cyber cursor's layer above the terminal; main-thread only.
        var overlay: CyberCursorOverlay?
        var cyberEnabled = true
        private var covered = false
        private var lastScrollPosition = 1.0

        /// How long a closed stream waits before it is opened again, and
        /// how long a refusal (the session not hosted *yet*) waits.
        static let reconnectDelay: TimeInterval = 1.0
        static let refusedDelay: TimeInterval = 2.0
        /// Resizes are stated once the pane has stopped moving.
        static let resizeDebounce: TimeInterval = 0.1

        init(client: DaemonClient,
             onSize: @escaping (Int, Int) -> Void,
             onTitle: @escaping (String) -> Void,
             onNote: @escaping (String) -> Void,
             onExit: @escaping () -> Void,
             onFocus: @escaping (Bool) -> Void) {
            self.client = client
            self.onSize = onSize
            self.onTitle = onTitle
            self.onNote = onNote
            self.onExit = onExit
            self.onFocus = onFocus
        }

        deinit {
            focusTimer?.invalidate()
            stream?.cancel()
            // `dismantleNSView` calls `shutdown()` on every teardown, so this
            // is insurance rather than a found leak — but a coordinator that
            // outlived its pane while still observing key-window changes
            // would claim a caret in a window it no longer draws in.
            if let keyWindowObserver {
                NotificationCenter.default.removeObserver(keyWindowObserver)
            }
        }

        // MARK: the stream

        func attach(session: String) {
            self.session = session
            exited = false
            linked = nil
            lastSize = (0, 0)
            // A held refusal is the old session's: a row switch must not
            // draw it over the new one's first open.
            note = TerminalNoteHold()
            if let view {
                // Re-asserted on every attach: the look is the pane's, and
                // `optionAsMetaKey` in particular must not be able to survive
                // a session change in whatever state something left it.
                TerminalLook.apply(to: view)
                TerminalLook.applyCaret(to: view, cyber: cyberEnabled)
                view.getTerminal().setup(isReset: true)
            }
            lastScrollPosition = 1
            overlay?.reset()
            open()
        }

        func shutdown() {
            closed = true
            reconnect?.cancel()
            resize?.cancel()
            stream?.cancel()
            stream = nil
            focusTimer?.invalidate()
            focusTimer = nil
            visibleWatch?.cancel()
            visibleWatch = nil
            hidden = HiddenTerminalBuffer()
            overlay?.stop()
            if let keyWindowObserver {
                NotificationCenter.default.removeObserver(keyWindowObserver)
                self.keyWindowObserver = nil
            }
        }

        /// What the SwiftUI side states on every update: the switch, Reduce
        /// Motion, the session's bucket and the cover. All four are cheap
        /// no-ops when unchanged.
        func updateCyber(enabled: Bool, reduced: Bool, bucket: String?, covered: Bool) {
            if enabled != cyberEnabled {
                cyberEnabled = enabled
                if let view { TerminalLook.applyCaret(to: view, cyber: enabled) }
            }
            self.covered = covered
            guard let overlay else { return }
            overlay.setEnabled(enabled)
            overlay.setReduced(reduced)
            overlay.setVisible(MainActor.assumeIsolated({ client.visible }) && !covered)
            overlay.noteBucket(bucket)
        }

        /// SwiftTerm reports position 0 for the alternate screen, which has
        /// no scrollback to be scrolled back through; only the normal buffer
        /// at less than 1 is "scrolled back".
        private func refreshScrolledBack() {
            guard let view else { return }
            let back = CyberScheduler.isScrolledBack(canScroll: view.canScroll,
                                                     position: lastScrollPosition)
            overlay?.setScrolledBack(back)
        }

        private func link(_ up: Bool) {
            guard linked != up else { return }
            linked = up
            onLink(up)
        }

        private func open() {
            reconnect?.cancel()
            stream?.cancel()
            // Before the new connection can call back: it opens with a reset
            // and a full paint, so nothing the old one held may replay over it.
            hidden = HiddenTerminalBuffer()
            guard !closed, !session.isEmpty else { return }
            generation += 1
            let gen = generation
            let client = self.client
            let conn = MainActor.assumeIsolated { client.terminalStream(session: session) }
            conn.onOpen = { [weak self] in
                DispatchQueue.main.async {
                    guard let self, gen == self.generation else { return }
                    // Every open starts from a blank terminal: the daemon's
                    // first frames are a full paint. A held refusal stays
                    // on screen until those bytes arrive.
                    self.view?.getTerminal().setup(isReset: true)
                    self.onNote(self.note.opened())
                    self.restateSize()
                }
            }
            conn.onData = { [weak self] data in
                DispatchQueue.main.async {
                    guard let self, gen == self.generation, let view = self.view else { return }
                    self.link(true)
                    // Decided here, on main, in frame order: a hidden panel
                    // holds the bytes and the visible edge replays them.
                    if MainActor.assumeIsolated({ self.client.visible }) {
                        if let cleared = self.note.received() { self.onNote(cleared) }
                        view.feed(byteArray: [UInt8](data)[...])
                        self.refreshScrolledBack()
                        self.overlay?.noteOutput()
                    } else {
                        self.hidden.hold(data)
                    }
                }
            }
            conn.onExit = { [weak self] in
                DispatchQueue.main.async {
                    guard let self, gen == self.generation else { return }
                    self.exited = true
                    self.onExit()
                }
            }
            conn.onRefused = { [weak self] status, detail in
                DispatchQueue.main.async {
                    guard let self, gen == self.generation else { return }
                    if status == 403 {
                        MainActor.assumeIsolated { self.client.noteStreamAuthRefused() }
                    }
                    self.onNote(self.note.refused(detail))
                }
            }
            conn.onClosed = { [weak self] in
                DispatchQueue.main.async {
                    guard let self, gen == self.generation else { return }
                    self.stream = nil
                    if !self.exited, !self.closed { self.link(false) }
                    self.scheduleReconnect()
                }
            }
            stream = conn
            conn.start()
        }

        private func scheduleReconnect() {
            guard !closed, !exited else { return }
            reconnect?.cancel()
            let item = DispatchWorkItem { [weak self] in self?.open() }
            reconnect = item
            DispatchQueue.main.asyncAfter(deadline: .now() + Self.reconnectDelay, execute: item)
        }

        private func restateSize() {
            guard let view, let stream else { return }
            let cols = max(view.getTerminal().cols, 1)
            let rows = max(view.getTerminal().rows, 1)
            lastSize = (cols, rows)
            stream.send(cols: cols, rows: rows)
            onSize(cols, rows)
        }

        // MARK: focus

        func startFocusWatch() {
            guard focusTimer == nil else { return }
            let timer = Timer(timeInterval: 0.15, repeats: true) { [weak self] _ in
                self?.sampleFocus()
            }
            focusTimer = timer
            RunLoop.main.add(timer, forMode: .common)
            // The poll stays as the floor; this only makes the flag settle in
            // the same run-loop pass as the window change instead of up to
            // 150 ms later, and claims the caret back when the panel is
            // brought to the front with the pane drawn.
            keyWindowObserver = NotificationCenter.default.addObserver(
                forName: NSWindow.didBecomeKeyNotification,
                object: nil, queue: .main
            ) { [weak self] note in
                guard let self, let view = self.view else { return }
                guard let window = note.object as? NSWindow,
                      window === view.window else { return }
                if TerminalKeys.claimsCaret(
                    paneAttached: view.window != nil,
                    windowIsKey: window.isKeyWindow,
                    currentIsTerminal: window.firstResponder === view,
                    currentIsEditable: DictationFocus.isEditing(window),
                    askHolds: (view as? PaneTerminalView)?.askHolds == true) {
                    window.makeFirstResponder(view)
                }
                self.sampleFocus()
            }
            // The visible edge replays what a hidden pane held. The flag is
            // only ever written on main, so the sink runs there — and runs in
            // the flag's `willSet`, before any later byte's main hop can read
            // the new value, so held bytes always land ahead of fresh ones.
            let client = self.client
            visibleWatch = MainActor.assumeIsolated { client.$visible }
                .removeDuplicates()
                .sink { [weak self] now in
                    guard let self else { return }
                    self.overlay?.setVisible(now && !self.covered)
                    guard now else { return }
                    self.releaseHidden()
                }
        }

        /// Feed what arrived while hidden, in one `feed`, or — past the
        /// buffer's cap — reopen the stream so the daemon's paint redraws
        /// the whole screen rather than a truncated run of bytes.
        private func releaseHidden() {
            #if DEBUG
            dispatchPrecondition(condition: .onQueue(.main))
            #endif
            switch hidden.drain() {
            case .nothing:
                return
            case .bytes(let data):
                guard let view else { return }
                if let cleared = note.received() { onNote(cleared) }
                view.feed(byteArray: [UInt8](data)[...])
                refreshScrolledBack()
                overlay?.noteOutput()
            case .repaint:
                Trace.log("terminal held bytes overflowed; repainting")
                open()
            }
        }

        private func sampleFocus() {
            guard let view else { return }
            // Key window as well as first responder: a pane left behind an
            // open card or settings window still *is* its window's first
            // responder, and a flag stuck true there would hand every
            // triage key to a terminal nobody is typing into.
            let focused = view.window?.isKeyWindow == true
                && view.window?.firstResponder === view
            if focused != reportedFocus {
                reportedFocus = focused
                onFocus(focused)
            }
        }

        // MARK: TerminalViewDelegate

        func sizeChanged(source: TerminalView, newCols: Int, newRows: Int) {
            let size = (max(newCols, 1), max(newRows, 1))
            resize?.cancel()
            let item = DispatchWorkItem { [weak self] in
                guard let self, size != self.lastSize else { return }
                self.lastSize = size
                self.stream?.send(cols: size.0, rows: size.1)
                self.onSize(size.0, size.1)
            }
            resize = item
            DispatchQueue.main.asyncAfter(deadline: .now() + Self.resizeDebounce, execute: item)
        }

        func setTerminalTitle(source: TerminalView, title: String) {
            onTitle(title)
        }

        func send(source: TerminalView, data: ArraySlice<UInt8>) {
            guard !exited else { return }
            // The whole frame, before a paste is chunked: ESC CR must be seen
            // as ESC CR, not as the CR it ends in.
            overlay?.noteInput([UInt8](data))
            // Reports the emulator answers by itself come this way too.
            if NSApp.currentEvent?.type == .keyDown,
               view?.window?.firstResponder === view { onUse() }
            guard let stream else {
                onNote("The terminal is reconnecting; that key was not sent.")
                return
            }
            // A multi-line paste is one `insertText` and so one frame; the
            // daemon refuses a raw write over `TERMINAL_MAX_RAW_BYTES` whole,
            // and a refused paste lands as an orange note instead of as text.
            // Order is kept because `TerminalStreamConnection` serialises
            // every write on its own queue. Still one socket, still no drain
            // wait.
            for chunk in TerminalKeys.chunks(Data(data)) {
                stream.send(input: chunk)
            }
        }

        func scrolled(source: TerminalView, position: Double) {
            lastScrollPosition = position
            refreshScrolledBack()
        }

        func hostCurrentDirectoryUpdate(source: TerminalView, directory: String?) {}

        func requestOpenLink(source: TerminalView, link: String, params: [String: String]) {}

        func bell(source: TerminalView) {}

        func clipboardCopy(source: TerminalView, content: Data) {
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setData(content, forType: .string)
        }

        /// **The OSC-52 read stays unanswered, and that is the decision.**
        ///
        /// This is not "an agent asking for the clipboard". SwiftTerm's
        /// `oscClipboard` answers a bare `ESC ] 52 ; c ; ?` by base64-ing
        /// whatever this returns and `sendResponse`-ing it **up the pty, onto
        /// the input line** — and the trigger is *output the pty printed*,
        /// not a gesture a person made: `cat` of an untrusted file, a diff, a
        /// stray `printf`. Answering it would hand the whole system clipboard,
        /// passwords and tokens included, to whatever is running, with no
        /// prompt and no log line. Terminal.app does not implement the read,
        /// VS Code does not, and iTerm2 requires opt-in — so answering would
        /// be *more* permissive than all three of this pane's parity targets,
        /// and the phone's identical delegate returns nil too. The **write**
        /// half (`clipboardCopy`) stays, and it is not free: it is reachable
        /// from pty output the same way, and an agent printing
        /// `ESC ] 52 ; c ; <base64>` replaces the person's clipboard silently.
        /// It is kept because it is the direction a person still has to act
        /// on — the substituted text does nothing until they paste it — and
        /// because it is what the pane has always done; gating it is its own
        /// change, recorded in `docs/panel-window-contract.md`.
        ///
        /// ⌘V does not come this way at all — `TerminalView.paste(_:)` reads
        /// `NSPasteboard.general` itself, on a keystroke.
        func clipboardRead(source: TerminalView) -> Data? { nil }

        func iTermContent(source: TerminalView, content: ArraySlice<UInt8>) {}

        func rangeChanged(source: TerminalView, startY: Int, endY: Int) {}
    }
}

/// The size the header shows, held outside the `View` value so a live
/// resize reaches it.
private final class PtySize {
    var cols: Int
    var rows: Int
    init(cols: Int, rows: Int) {
        self.cols = cols
        self.rows = rows
    }
}


/// Who holds the caret and the keys AppKit will not carry to it.
///
/// **Focus.** The panel's key monitor decides whether a press is text or
/// triage, and the published `KeyRouter.terminalFocused` reaches it one
/// focus-poll late. `holdsCaret` is the floor underneath it: at the instant
/// of the press, is the window's first responder a hosted terminal? It only
/// ever widens the pass-through, exactly as `DictationFocus.isEditing` does
/// for text fields.
///
/// **The line edits.** A key carrying ⌘ never reaches SwiftTerm's own key
/// handling: `keyDown` hands it to `interpretKeyEvents`, which turns it into
/// a standard editing selector, and `doCommand(by:)` answers one it has no
/// case for by printing "Unhandle selector" and sending nothing. So **⌘⌫ did
/// nothing at all** — the shortcut every macOS terminal spends on "clear the
/// line" — and neither did ⌘⌦ or fn-⌫; ⌘← and ⌘→ were answered with the
/// Emacs *word* moves, which is not where the line ends. The table that says
/// what each combination is for is `TerminalKeys.verdict`; `send` below posts
/// its bytes through the view's own delegate, the one path every other
/// keystroke takes. SwiftTerm's `keyDown` is `public` and not `open`, so that
/// cannot be a subclass; the monitor is the seam we do own.
enum TerminalFocus {
    /// The key that was down when a question gave the caret to the terminal.
    private static var handed: UInt16?

    static func handOver(_ event: NSEvent?) {
        handed = event?.type == .keyDown ? event?.keyCode : nil
    }

    /// A question that had the keyboard went away by itself: for this long
    /// the terminal takes no typed key, so one meant for the question reaches
    /// nobody. A press on the terminal ends it.
    static let quietSeconds = 0.5
    private static var quietUntil: Date?

    static func quiet(_ on: Bool = true, now: Date = Date()) {
        quietUntil = on ? now.addingTimeInterval(quietSeconds) : nil
    }

    /// Whether a press is that same key still held down, or one meant for the
    /// question that just left: Escape on the question must not go on as
    /// Escape to the agent.
    static func stillHandedOver(keyCode: UInt16, isRepeat: Bool, command: Bool = false,
                                now: Date = Date()) -> Bool {
        if isRepeat, keyCode == handed { return true }
        handed = nil
        guard let until = quietUntil else { return false }
        guard now < until else {
            quietUntil = nil
            return false
        }
        guard !command else { return false }
        handed = keyCode
        return true
    }

    /// The window whose question let go of the keyboard while nobody has it.
    private static weak var unclaimed: NSWindow?

    static func nobody(_ on: Bool, in window: NSWindow?) {
        // A terminal that is gone knows no window any more: an end always ends it.
        unclaimed = on ? window : nil
    }

    /// Whether a plain press was meant for that question: no key of the
    /// window's own then, which would act on the agent. The arrows still walk.
    static func meantForQuestion(keyCode: UInt16, in window: NSWindow?) -> Bool {
        guard let unclaimed, unclaimed === window else { return false }
        return !(123...126).contains(keyCode)
    }

    static func holdsCaret(_ window: NSWindow?) -> Bool {
        terminal(in: window) != nil
    }

    static func terminal(in window: NSWindow?) -> TerminalView? {
        window?.firstResponder as? TerminalView
    }

    /// Hand `bytes` to the focused terminal's delegate — the same route its
    /// own `keyDown` takes. False where nothing is focused.
    @discardableResult
    static func send(_ bytes: [UInt8], to window: NSWindow?) -> Bool {
        guard let view = terminal(in: window),
              let delegate = view.terminalDelegate else { return false }
        delegate.send(source: view, data: bytes[...])
        return true
    }
}
