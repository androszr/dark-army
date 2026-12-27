import AppKit
import Combine
import SwiftUI

/// Where a card's window stands when it opens.
enum CardWindowPlace {
    /// How far a new window stands right of and below the last one.
    static let step: CGFloat = 28

    /// The first window in the middle of the screen at the size it opens at;
    /// every later one at the last one's size, a step on, inside the screen.
    /// Where a step would leave the screen the row starts again at its top.
    static func frame(after last: NSRect?, visible: NSRect, factor: CGFloat) -> NSRect {
        guard let last else {
            let size = NSSize(width: CardWindowMetrics.defaultWidth * factor,
                              height: CardWindowMetrics.defaultHeight * factor)
            return PanelPlacement.clamped(
                NSRect(x: (visible.midX - size.width / 2).rounded(),
                       y: (visible.midY - size.height / 2).rounded(),
                       width: size.width, height: size.height),
                to: visible, scale: factor)
        }
        var next = last.offsetBy(dx: step, dy: -step)
        if next.maxX > visible.maxX { next.origin.x = visible.minX + step }
        if next.minY < visible.minY { next.origin.y = visible.maxY - next.height }
        return PanelPlacement.clamped(next, to: visible, scale: factor)
    }
}

/// A window for each open card. `BoardState` says which cards are open and
/// holds what each window reads and types; this only makes, fronts and closes
/// the windows (`docs/panel-window-contract.md`, *A window for each card*).
@MainActor
final class CardWindows {
    /// One card's window and what stands in it.
    private final class Open: NSObject, NSWindowDelegate {
        let id: String
        let window: NSWindow
        let host: ScaleHostView
        let feed: CardSheetFeed
        /// Closed from here: the delegate's own call must do nothing.
        var closing = false
        weak var owner: CardWindows?

        init(id: String, window: NSWindow, host: ScaleHostView, feed: CardSheetFeed,
             owner: CardWindows) {
            self.id = id
            self.window = window
            self.host = host
            self.feed = feed
            self.owner = owner
        }

        // `System.Notification`: this module has a `Notification` of its own.

        func windowWillClose(_ notification: System.Notification) {
            _ = notification
            owner?.willClose(self)
        }

        func windowDidBecomeKey(_ notification: System.Notification) {
            _ = notification
            CardWindowFront.shared.id = id
        }

        func windowDidResignKey(_ notification: System.Notification) {
            _ = notification
            if CardWindowFront.shared.id == id { CardWindowFront.shared.id = nil }
        }

        func windowDidChangeOcclusionState(_ notification: System.Notification) {
            _ = notification
            owner?.seen(self)
        }

        func windowDidMiniaturize(_ notification: System.Notification) {
            _ = notification
            owner?.seen(self)
        }

        func windowDidDeminiaturize(_ notification: System.Notification) {
            _ = notification
            owner?.seen(self)
        }

        func windowWillEnterFullScreen(_ notification: System.Notification) {
            _ = notification
            FullScreenToolbar.set(window, fullScreen: true)
        }

        func windowDidExitFullScreen(_ notification: System.Notification) {
            _ = notification
            FullScreenToolbar.set(window, fullScreen: false)
        }
    }

    private let client: DaemonClient
    private let state: BoardState
    /// False in tests: a window made there must never reach the screen.
    private let ordersOnScreen: Bool
    private var windows: [String: Open] = [:]
    private var bag: Set<AnyCancellable> = []
    /// The size and place the next window starts from.
    private var last: NSRect?

    /// A window came on screen, left it or was covered.
    var onOcclusionChange: (() -> Void)?
    /// The screen of the main window, where the first card's window opens.
    var screenHint: (() -> NSScreen?)?

    init(client: DaemonClient, state: BoardState, ordersOnScreen: Bool = true) {
        self.client = client
        self.state = state
        self.ordersOnScreen = ordersOnScreen
        state.cardFronted.sink { [weak self] model in self?.front(model) }
            .store(in: &bag)
        state.cardClosed.sink { [weak self] id in self?.close(id) }
            .store(in: &bag)
    }

    // MARK: - Opening

    private func front(_ model: CardWindowModel) {
        let open = windows[model.id] ?? make(model)
        if open.window.isMiniaturized { open.window.deminiaturize(nil) }
        if ordersOnScreen { open.window.makeKeyAndOrderFront(nil) }
    }

    private func make(_ model: CardWindowModel) -> Open {
        let factor = PanelScale.factor(client.context.settings.panelScale)
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: CardWindowMetrics.defaultWidth,
                                height: CardWindowMetrics.defaultHeight),
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
            backing: .buffered, defer: false)
        window.identifier = NSUserInterfaceItemIdentifier("bob-card")
        // The card's row stands in the title bar, as in the main window; the
        // title itself is for the Window menu and VoiceOver.
        window.title = Self.title(model.card)
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.titlebarSeparatorStyle = .none
        window.toolbar = NSToolbar(identifier: "bob-card")
        window.toolbarStyle = .unified
        window.isMovableByWindowBackground = false
        window.isReleasedWhenClosed = false
        window.level = .normal
        window.backgroundColor = Theme.nsBg
        window.isOpaque = true
        window.collectionBehavior = [.moveToActiveSpace]
        window.appearance = NSAppearance(named: .darkAqua)
        let feed = CardSheetFeed(client: client, cardId: model.id)
        let hosting = NSHostingView(
            rootView: CardPage(client: client, state: state, model: model, feed: feed)
                .signalLook(client))
        let host = ScaleHostView(hosting: hosting)
        host.factor = factor
        window.contentView = host
        let open = Open(id: model.id, window: window, host: host, feed: feed, owner: self)
        window.delegate = open
        windows[model.id] = open
        let screen = screenHint?() ?? NSScreen.main
        setMinSize(window, factor: factor, screen: screen)
        if let visible = (last.flatMap { frame in
            NSScreen.screens.first { $0.frame.intersects(frame) }
        } ?? screen)?.visibleFrame {
            window.setFrame(CardWindowPlace.frame(after: last, visible: visible, factor: factor),
                            display: false)
        }
        last = window.frame
        return open
    }

    static func title(_ card: BoardCard) -> String {
        let name = card.title.trimmingCharacters(in: .whitespacesAndNewlines)
        return name.isEmpty ? "Card" : name
    }

    private func setMinSize(_ window: NSWindow, factor: CGFloat, screen: NSScreen?) {
        let wanted = NSSize(width: CardWindowMetrics.minWidth * factor,
                            height: CardWindowMetrics.minHeight * factor)
        window.contentMinSize = PanelScale.cappedContentMinSize(
            wanted, visible: screen?.visibleFrame.size ?? wanted)
    }

    /// The panel's size dial reaches every card's window.
    func applyScale(_ percent: Int) {
        let factor = PanelScale.factor(percent)
        for open in windows.values where open.host.factor != factor {
            open.host.factor = factor
            setMinSize(open.window, factor: factor, screen: open.window.screen)
            var frame = open.window.frame
            frame.size.width = max(frame.width, CardWindowMetrics.minWidth * factor)
            frame.size.height = max(frame.height, CardWindowMetrics.minHeight * factor)
            if let visible = (open.window.screen ?? NSScreen.main)?.visibleFrame {
                frame = PanelPlacement.clamped(frame, to: visible, scale: factor)
            }
            if frame != open.window.frame { open.window.setFrame(frame, display: true) }
        }
    }

    // MARK: - Closing

    /// Every window, whatever it holds: both ways the main window is put away
    /// end here. The words stay with `BoardState`.
    func closeAll() {
        for id in Array(windows.keys) { state.closeCard(id) }
        for id in Array(windows.keys) { close(id) }
    }

    /// `BoardState` closed the card: its window goes too.
    private func close(_ id: String) {
        guard let open = windows[id], !open.closing else { return }
        open.closing = true
        last = open.window.frame
        if open.window.isMiniaturized { open.window.deminiaturize(nil) }
        open.window.close()
        letGo(open)
    }

    /// The person closed the window: the card is closed with it.
    private func willClose(_ open: Open) {
        guard !open.closing else { return }
        open.closing = true
        last = open.window.frame
        state.closeCard(open.id)
        letGo(open)
    }

    /// The window is let go on the turn after its close, never inside it. The
    /// same card opened again at once has a window of its own by then.
    private func letGo(_ open: Open) {
        if windows[open.id] === open { windows[open.id] = nil }
        if CardWindowFront.shared.id == open.id { CardWindowFront.shared.id = nil }
        onOcclusionChange?()
        DispatchQueue.main.async {
            open.window.delegate = nil
            open.window.contentView = nil
        }
    }

    private func seen(_ open: Open) {
        // A test's window is never ordered front, and always reads.
        if ordersOnScreen { open.feed.isSeen = open.window.occlusionState.contains(.visible) }
        onOcclusionChange?()
    }

    // MARK: - Whose key

    /// Whether a press belongs to one of the cards' windows, its pop-ups and
    /// its sheets included.
    func owns(_ candidate: NSWindow?) -> Bool { card(of: candidate) != nil }

    /// One of them has the keys, for an event that arrives with no window.
    var isKey: Bool { card(of: NSApp?.keyWindow) != nil }

    private func card(of candidate: NSWindow?) -> Open? {
        var window = candidate
        while let at = window {
            if let hit = windows.values.first(where: { $0.window === at }) { return hit }
            window = at.parent ?? at.sheetParent
        }
        return nil
    }

    /// The card in front, for the File menu's Edit Card and Save.
    var frontCard: CardWindowModel? {
        card(of: NSApp?.keyWindow).flatMap { state.cardModel($0.id) }
    }

    /// Anyone able to see one of them, for the reading of the stream.
    var isVisiblyOnScreen: Bool {
        windows.values.contains {
            $0.window.isVisible && $0.window.occlusionState.contains(.visible)
        }
    }

    /// Test seam: a card's window, once it is open.
    func windowForTesting(_ id: String) -> NSWindow? { windows[id]?.window }
    var countForTesting: Int { windows.count }
}

/// What stands in a card's window: the card, or why there is none.
struct CardPage: View {
    let client: DaemonClient
    let state: BoardState
    @ObservedObject var model: CardWindowModel
    @ObservedObject var feed: CardSheetFeed
    /// Where the window's three buttons end, in the page's own points.
    @State private var lights: CGFloat = 71

    var body: some View {
        Group {
            switch feed.presence {
            case .here:
                CardWindowView(client: client, state: state, card: model.card, model: model,
                               feed: feed)
            case .loading:
                LookLoading("Loading the card")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            case .gone:
                LookEmptyPage(symbol: "rectangle.slash", title: "This card is gone",
                              detail: "It was removed from the board.",
                              verb: LookVerb(id: "close", title: "Close", role: .outlined) {
                                  state.closeCard(model.id)
                              })
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Look.canvas)
        // A press held in this window shows its Undo here as well.
        .overlay(alignment: .bottom) { WindowToast(card: model.id) }
        .background {
            CardWindowTitle(words: CardWindows.title(model.card), lights: $lights)
        }
        .environment(\.cardLightsRight, lights)
        .onReceive(feed.$card) { if let card = $0 { model.take(card) } }
        .onReceive(feed.$presence) { model.gone = $0 == .gone }
        .ignoresSafeArea(.container, edges: .top)
        .preferredColorScheme(.dark)
    }
}

private struct CardLightsRightKey: EnvironmentKey {
    static let defaultValue: CGFloat = 0
}

extension EnvironmentValues {
    /// Where the window's own three buttons end; the card's row starts after.
    var cardLightsRight: CGFloat {
        get { self[CardLightsRightKey.self] }
        set { self[CardLightsRightKey.self] = newValue }
    }
}

/// Keeps the window's own title the card's name, and reads where its three
/// buttons end: nowhere in full screen, where they are hidden.
private struct CardWindowTitle: NSViewRepresentable {
    let words: String
    @Binding var lights: CGFloat

    final class Reader: NSView {
        var read: (() -> Void)?
        override func viewDidMoveToWindow() { super.viewDidMoveToWindow(); read?() }
        override func layout() { super.layout(); read?() }
    }

    func makeNSView(context: Context) -> Reader { Reader() }

    func updateNSView(_ view: Reader, context: Context) {
        let words = self.words
        view.read = { [weak view] in
            DispatchQueue.main.async {
                guard let view, let window = view.window else { return }
                if window.title != words { window.title = words }
                let right = Self.lightsRight(window, scale: view)
                if abs(right - lights) > 0.5 { lights = right }
            }
        }
        view.read?()
    }

    static func lightsRight(_ window: NSWindow, scale view: NSView) -> CGFloat {
        if window.styleMask.contains(.fullScreen) { return 0 }
        guard let zoom = window.standardWindowButton(.zoomButton),
              let holder = zoom.superview else { return 0 }
        let right = holder.convert(zoom.frame, to: nil).maxX
        // Through the page's own scale: its points are not the window's.
        return max(0, view.convert(NSPoint(x: right, y: 0), from: nil).x)
    }
}
