import AppKit
import Combine
import SwiftUI

/// What the menu's view reads. Made when the menu opens and dropped when it
/// closes, so nothing of it is drawn, or stays marked, in between.
@MainActor
final class StripMenuModel: ObservableObject {
    /// A row that leads away: the menu closes, then this happens.
    enum Way: Equatable { case window, need(String), limits, settings, quit }

    @Published var page: StripMenuRules.Page = .loading
    @Published var armed = false
    /// The room under the strip on its screen, in the menu's own points.
    @Published var room: CGFloat = 640
    var onLeave: ((Way) -> Void)?
    var onStop: (() -> Void)?
    var onPause: ((Bool) -> Void)?
    var onRetry: (() -> Void)?
    var onHeight: ((CGFloat) -> Void)?
}

/// Non-activating and key-able: the app in front stays in front while the
/// keys are the menu's.
final class StripMenuPanel: NSPanel {
    /// True when the menu took the key.
    var onKey: ((NSEvent) -> Bool)?

    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }

    override func sendEvent(_ event: NSEvent) {
        if event.type == .keyDown, onKey?(event) == true { return }
        super.sendEvent(event)
    }

    override func performKeyEquivalent(with event: NSEvent) -> Bool {
        if onKey?(event) == true { return true }
        return super.performKeyEquivalent(with: event)
    }
}

/// The menu a right-click on the strip opens
/// (`docs/panel-window-contract.md`, *The strip's menu*). It adds no write:
/// an answer is `AskPresses`', and every other row is a verb the window has.
@MainActor
final class StripMenuWindowController: NSObject, NSWindowDelegate {
    private struct Told {
        let id: String
        let stamp: Int
    }

    private let client: DaemonClient
    private let presses: AskPresses
    /// The row verbs a press goes through until the window has its own.
    private let actions = RowActions()
    /// False in a test: built and never put on the screen.
    private let onScreen: Bool
    private let send: (String, Any?) -> Void
    private let track: (String, [String: Any]) -> Void

    private(set) var window: StripMenuPanel?
    private(set) var model: StripMenuModel?
    private var scaleHost: ScaleHostView?
    private var anchor: CGRect?
    private var askedAt = Date()
    private var height: CGFloat = 120
    private var counted = false
    /// Held presses the menu bar app was told about, by their ask.
    private var told: [Ask.Key: Told] = [:]
    private var watches: Set<AnyCancellable> = []
    private var monitors: [Any] = []
    private var deadline: Task<Void, Never>?
    private var disarm: Task<Void, Never>?
    private var armedAt = Date.distantPast
    /// The time; a test's own.
    var clock: () -> Date = { Date() }

    /// The rows that lead to the window; the app delegate's.
    var onLeave: ((StripMenuModel.Way) -> Void)?

    init(client: DaemonClient, presses: AskPresses = .shared, onScreen: Bool = true,
         send: @escaping (String, Any?) -> Void = { Panel.send(action: $0, value: $1) },
         track: @escaping (String, [String: Any]) -> Void = { name, props in
             MainActor.assumeIsolated { PanelAnalytics.track(name, props) }
         }) {
        self.client = client
        self.presses = presses
        self.onScreen = onScreen
        self.send = send
        self.track = track
        super.init()
        presses.onEnd = { [weak self] key, stamp, ending in
            self?.ended(key, stamp: stamp, ending: ending)
        }
    }

    var isOpen: Bool { model != nil }

    func owns(_ candidate: NSWindow?) -> Bool {
        guard let candidate, let window else { return false }
        return candidate === window || candidate.parent === window
    }

    var isKey: Bool { window?.isKeyWindow ?? false }

    // MARK: - opening

    /// The strip's right-click: a second one puts the menu away.
    func toggle(anchor: CGRect?) {
        if isOpen { close() } else { open(anchor: anchor) }
    }

    func open(anchor: CGRect?) {
        guard !isOpen else { return }
        self.anchor = anchor
        presses.attachIfNeeded(client: client, actions: actions)
        // What was held when the menu last closed shows its Undo here again.
        withdrawTold()
        askedAt = Date()
        counted = false
        let model = StripMenuModel()
        model.onLeave = { [weak self] in self?.leave($0) }
        model.onStop = { [weak self] in self?.pressStop() }
        model.onPause = { [weak self] in self?.send("pause_notifications", $0) }
        model.onRetry = { [weak self] in self?.retry() }
        model.onHeight = { [weak self] in self?.fit($0) }
        self.model = model
        client.stripMenuOpen = true
        presses.showing(.menu, true)
        client.$live.sink { [weak self] live in self?.settle(live: live) }
            .store(in: &watches)
        client.$snapshot.dropFirst().receive(on: DispatchQueue.main)
            .sink { [weak self] _ in self?.presses.prune() }
            .store(in: &watches)
        watchDeadline()
        build(model)
        watchClicks()
        if onScreen { window?.makeKeyAndOrderFront(nil) }
        Trace.log("strip menu open")
    }

    private func build(_ model: StripMenuModel) {
        let host = ScaleHostView(hosting: NSHostingView(
            rootView: StripMenuView(client: client, model: model, presses: presses)
                .signalLook(client)))
        host.factor = PanelScale.factor(client.context.settings.panelScale)
        let win = StripMenuPanel(
            contentRect: NSRect(x: 0, y: 0, width: StripMenuRules.width, height: height),
            styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        win.contentView = host
        win.delegate = self
        win.level = .popUpMenu
        win.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        win.isOpaque = false
        win.backgroundColor = .clear
        win.hasShadow = true
        win.hidesOnDeactivate = false
        // Shown while Dark Army itself is hidden with ⌘H.
        win.canHide = false
        win.isReleasedWhenClosed = false
        // Light and dark follow the Mac, not *Always dark*: it hangs from the
        // menu bar, over the person's own desktop.
        win.appearance = nil
        win.setAccessibilityLabel("Dark Army")
        win.onKey = { [weak self] in self?.take($0) ?? false }
        scaleHost = host
        window = win
        place()
    }

    /// The view measured itself.
    private func fit(_ wanted: CGFloat) {
        guard wanted > 0, abs(wanted - height) > 0.5 else { return }
        height = wanted
        place()
    }

    private func place() {
        guard let window, let scaleHost else { return }
        let factor = scaleHost.factor
        let screen = screen().visibleFrame
        let top = min(anchor?.minY ?? screen.maxY, screen.maxY) - TalkRules.gapBelowBar
        let room = max(160, top - screen.minY - TalkRules.gapBelowBar)
        if model?.room != room / factor { model?.room = room / factor }
        let size = CGSize(width: StripMenuRules.width * factor,
                          height: min(height * factor, room))
        let origin = TalkRules.pillOrigin(anchor: anchor, screen: screen, size: size)
        window.setFrame(NSRect(origin: origin, size: size), display: true)
    }

    /// The screen holding the strip, else the main one.
    private func screen() -> NSScreen {
        if let anchor, let hit = NSScreen.screens.first(where: {
            $0.frame.contains(CGPoint(x: anchor.midX, y: anchor.midY))
        }) { return hit }
        return NSScreen.main ?? NSScreen.screens[0]
    }

    // MARK: - loading

    private func settle(live: Bool) {
        guard let model else { return }
        // The picture was live and is not: the wait starts again.
        if !live, model.page == .ready {
            askedAt = Date()
            watchDeadline()
        }
        let page = StripMenuRules.page(live: live, askedAt: askedAt, now: Date())
        if model.page != page { model.page = page }
        guard page != .loading, !counted else { return }
        counted = true
        // Off this turn: `$live` publishes before the picture beside it.
        DispatchQueue.main.async { [weak self] in
            MainActor.assumeIsolated { self?.count(ready: page == .ready) }
        }
    }

    private func count(ready: Bool) {
        let needs = NeedsYou.waiting(in: client.snapshot, now: client.snapshot.agentsStamp)
        let asks = ready ? AskModel.asks(needs.items, in: client.snapshot) : []
        track("strip_menu_opened",
              ["count": ready ? min(needs.count, 20) : 0,
               "answerable": min(asks.filter(\.answerableHere).count, 20)])
    }

    private func watchDeadline() {
        deadline?.cancel()
        deadline = Task { @MainActor [weak self] in
            try? await Task.sleep(for: .seconds(StripMenuRules.loadSeconds + 0.05))
            guard !Task.isCancelled, let self else { return }
            self.settle(live: self.client.live)
        }
    }

    private func retry() {
        askedAt = Date()
        settle(live: client.live)
        client.readAgain()
        watchDeadline()
    }

    // MARK: - keys

    private func take(_ event: NSEvent) -> Bool {
        guard isOpen, event.type == .keyDown else { return false }
        let flags = event.modifierFlags.intersection([.command, .shift, .option, .control])
        switch StripMenuRules.key(characters: event.charactersIgnoringModifiers,
                                  escape: event.keyCode == 53,
                                  command: flags.contains(.command),
                                  others: !flags.subtracting(.command).isEmpty) {
        case .close: close()
        case .settings: leave(.settings)
        case .quit: leave(.quit)
        case .undo:
            guard let last = presses.pressed(from: .menu).last(where: { !$0.sending })
            else { return true }
            presses.undo(last.ask.id)
        case .other: return false
        }
        return true
    }

    // MARK: - closing

    private func watchClicks() {
        guard onScreen else { return }
        let clicks: NSEvent.EventTypeMask = [.leftMouseDown, .rightMouseDown, .otherMouseDown]
        // Another app's window, the desktop or the menu bar.
        if let away = NSEvent.addGlobalMonitorForEvents(matching: clicks, handler: {
            [weak self] _ in MainActor.assumeIsolated { self?.clicked(at: NSEvent.mouseLocation) }
        }) { monitors.append(away) }
        // Another window of this process.
        if let own = NSEvent.addLocalMonitorForEvents(matching: clicks, handler: {
            [weak self] event in
            MainActor.assumeIsolated {
                guard let self, !self.owns(event.window) else { return }
                self.clicked(at: NSEvent.mouseLocation)
            }
            return event
        }) { monitors.append(own) }
        NSWorkspace.shared.notificationCenter
            .publisher(for: NSWorkspace.activeSpaceDidChangeNotification)
            .sink { [weak self] _ in MainActor.assumeIsolated { self?.close() } }
            .store(in: &watches)
    }

    func clicked(at point: CGPoint) {
        guard let window,
              StripMenuRules.closes(click: point, frame: window.frame, anchor: anchor)
        else { return }
        close()
    }

    /// Another window took the keys: the app in front was clicked or changed.
    func windowDidResignKey(_ notification: System.Notification) {
        guard isOpen, onScreen else { return }
        // A click on the strip brings its own answer a moment later.
        guard !(anchor?.contains(NSEvent.mouseLocation) ?? false) else { return }
        close()
    }

    /// The one way it goes, whatever closed it. A press still held stays
    /// held, with its Undo as a notification.
    func close() {
        guard isOpen else { return }
        model = nil
        watches.removeAll()
        monitors.forEach(NSEvent.removeMonitor)
        monitors = []
        deadline?.cancel()
        disarm?.cancel()
        window?.onKey = nil
        window?.delegate = nil
        window?.orderOut(nil)
        window?.contentView = nil
        window = nil
        scaleHost = nil
        presses.showing(.menu, false)
        tellHeld()
        syncStream()
        Trace.log("strip menu closed")
    }

    private func leave(_ way: StripMenuModel.Way) {
        // A quit sends what is held now; nothing else hurries it.
        if way == .quit { presses.flush() }
        close()
        if way == .quit {
            send("quit_app", nil)
        } else {
            onLeave?(way)
        }
    }

    // MARK: - Stop everything

    /// Armed, then done: the menu bar app's own rule for this verb.
    private func pressStop() {
        guard let model else { return }
        guard model.armed else {
            model.armed = true
            armedAt = clock()
            disarm?.cancel()
            disarm = Task { @MainActor [weak self] in
                try? await Task.sleep(for: .seconds(StripMenuRules.armSeconds))
                guard !Task.isCancelled else { return }
                self?.model?.armed = false
            }
            return
        }
        // The second half of a double-click confirms nothing.
        guard clock().timeIntervalSince(armedAt) >= StripMenuRules.armGuardSeconds
        else { return }
        AskPresses.dropEverythingHeld(asks: presses)
        close()
        send("kill_all", nil)
    }

    // MARK: - a press held after the menu closed

    /// One line each to the menu bar app, which posts the Undo. Ids and words
    /// already on the screen; never the answer itself.
    private func tellHeld() {
        for press in presses.pressed(from: .menu) where told[press.ask.id]?.stamp != press.stamp {
            let id = UUID().uuidString
            told[press.ask.id] = Told(id: id, stamp: press.stamp)
            // A parked question's `who` is its card's title, nobody told.
            var session = press.ask.session, who = press.ask.who
            if case .decision = press.ask.id { (session, who) = (press.ask.cardSession, "") }
            send("held_press", [
                "id": id, "session_id": session, "sending": press.sending,
                "words": StripMenuRules.heldTitle(who: who, words: press.words),
            ])
        }
    }

    private func withdrawTold() {
        for entry in told.values {
            send("held_press_ended", ["id": entry.id, "outcome": "shown", "sentence": ""])
        }
        told = [:]
    }

    private func ended(_ key: Ask.Key, stamp: Int, ending: AskPresses.Ending) {
        guard let entry = told[key], entry.stamp == stamp else { return }
        told[key] = nil
        var outcome = "sent"
        var sentence = ""
        switch ending {
        case .sent: break
        case .undone: outcome = "undone"
        case .refused(let why):
            outcome = "refused"
            sentence = String(why.prefix(300))
        }
        send("held_press_ended", ["id": entry.id, "outcome": outcome, "sentence": sentence])
        syncStream()
    }

    /// The notification's Undo. An id that is over says nothing: its ending
    /// has gone to the menu bar app already.
    func undo(id: String) {
        guard let key = told.first(where: { $0.value.id == id })?.key else { return }
        presses.undo(key)
    }

    /// The stream stays open while an answer from the menu waits: what it is
    /// compared with before it goes must be today's picture.
    private func syncStream() {
        client.stripMenuOpen = isOpen || !told.isEmpty
    }
}
