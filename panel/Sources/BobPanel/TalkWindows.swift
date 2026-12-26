import AppKit
import SwiftUI

/// What the two SwiftUI views read: the controller's state, and whether the
/// pointer is over a window (which pauses its reading timer).
@MainActor
final class TalkWindowModel: ObservableObject {
    @Published var state = TalkViewState()
    @Published var hovering = false
    /// False under Classic look (`signalGlassAllowed`); set on every update.
    @Published var glassAllowed = true
    /// The person's text size (`panel_scale`). The windows stay
    /// `TalkRules.windowWidth` wide; only the words grow.
    @Published var textScale: CGFloat = 1
    var onDismiss: (() -> Void)?
    var onOpenComm: (() -> Void)?
    var onStart: (() -> Void)?

    /// One of the look's type roles at the person's text size.
    func font(_ role: LookType, _ weight: Font.Weight = .regular) -> Font {
        Theme.prose(role.size * textScale, weight: weight)
    }
}

/// A borderless, non-activating panel that is never key: it must not take
/// the caret from the app the person is talking in.
private final class TalkPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

/// The "listening" pill and the answer bubble: two small panel-owned windows
/// hung below the status item. They join no Space switch and no
/// `publishSeen()`; `closeWindows()` takes both down.
@MainActor
final class TalkWindows: TalkWindowsDriving {
    var onDismiss: (() -> Void)? {
        get { model.onDismiss }
        set { model.onDismiss = newValue }
    }
    var onOpenComm: (() -> Void)? {
        get { model.onOpenComm }
        set { model.onOpenComm = newValue }
    }
    var onStart: (() -> Void)? {
        get { model.onStart }
        set { model.onStart = newValue }
    }

    static let step: TimeInterval = 0.25

    let model = TalkWindowModel()
    private weak var client: DaemonClient?
    /// False in a test: the windows are built and never put on the screen.
    private let onScreen: Bool
    /// Escape is borrowed machine-wide only while the bubble is up.
    private let borrowEscape: @MainActor (Bool) -> Void

    init(client: DaemonClient? = nil, onScreen: Bool = true,
         borrowEscape: @escaping @MainActor (Bool) -> Void = { @MainActor borrow in
             if borrow {
                 TalkHotKey.shared.registerEscape()
             } else {
                 TalkHotKey.shared.unregisterEscape()
             }
         }) {
        self.client = client
        self.onScreen = onScreen
        self.borrowEscape = borrowEscape
    }
    private var pill: NSPanel?
    private var bubble: NSPanel?
    private var pillShown = false
    private var bubbleShown = false
    private var timer: Timer?
    private(set) var clock: TalkRules.Clock?
    private var pausable = false
    private var shownPhase = TalkRules.Phase.idle
    private var shownOffer = false

    func update(_ state: TalkViewState, anchor: CGRect?) {
        model.state = state
        let settings = client?.context.settings
        model.glassAllowed = !(settings?.classicLook ?? false)
        model.textScale = PanelScale.factor(settings?.panelScale ?? PanelScale.defaultPercent)
        let changed = shownPhase != state.phase || shownOffer != state.offersStart
        switch state.phase {
        case .idle:
            close()
        case .reply, .asking:
            hidePill()
            showBubble(anchor: anchor)
            if changed {
                let chars = state.bubble?.text.count ?? 0
                startTimer(TalkRules.readingSeconds(chars: chars), pausable: true)
            }
        case .empty, .refused:
            hideBubble()
            showPill(anchor: anchor)
            if changed {
                let chars = state.phase == .refused ? state.message.count : 0
                // A pill with a button must not close under the pointer.
                startTimer(TalkRules.refusalHoldSeconds(chars: chars), pausable: state.offersStart)
            }
        case .listening, .starting, .sending, .waiting:
            hideBubble()
            stopTimer()
            showPill(anchor: anchor)
        }
        shownPhase = state.phase
        shownOffer = state.offersStart
    }

    func close() {
        stopTimer()
        hidePill()
        hideBubble()
        shownPhase = .idle
        shownOffer = false
        model.state = TalkViewState()
    }

    // MARK: Windows

    private func showPill(anchor: CGRect?) {
        let panel = pill ?? makePanel(TalkPillView(model: model))
        pill = panel
        place(panel, anchor: anchor)
        pillShown = true
        if onScreen { panel.orderFrontRegardless() }
    }

    private func showBubble(anchor: CGRect?) {
        let panel = bubble ?? makePanel(TalkBubbleView(model: model))
        bubble = panel
        place(panel, anchor: anchor)
        bubbleShown = true
        if onScreen { panel.orderFrontRegardless() }
        borrowEscape(true)
    }

    /// A window ordered out never hears the pointer leave, so the hover is
    /// dropped with it.
    private func hidePill() {
        if pillShown { model.hovering = false }
        pillShown = false
        pill?.orderOut(nil)
    }

    private func hideBubble() {
        if bubbleShown { model.hovering = false }
        bubbleShown = false
        bubble?.orderOut(nil)
        borrowEscape(false)
    }

    private func makePanel<V: View>(_ root: V) -> NSPanel {
        let host = NSHostingView(rootView: root)
        let panel = TalkPanel(contentRect: NSRect(x: 0, y: 0, width: TalkRules.windowWidth, height: 60),
                              styleMask: [.borderless, .nonactivatingPanel],
                              backing: .buffered, defer: false)
        panel.contentView = host
        panel.level = .statusBar
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.appearance = NSAppearance(named: .darkAqua)
        return panel
    }

    private func place(_ panel: NSPanel, anchor: CGRect?) {
        guard let host = panel.contentView else { return }
        host.layoutSubtreeIfNeeded()
        let fitted = host.fittingSize
        let size = CGSize(width: TalkRules.windowWidth, height: max(40, fitted.height))
        let screen = screen(for: anchor)
        let origin = TalkRules.pillOrigin(anchor: anchor, screen: screen.visibleFrame, size: size)
        panel.setFrame(NSRect(origin: origin, size: size), display: true)
    }

    /// The screen holding the anchor, else the main one.
    private func screen(for anchor: CGRect?) -> NSScreen {
        if let anchor {
            let point = CGPoint(x: anchor.midX, y: anchor.midY)
            if let hit = NSScreen.screens.first(where: { $0.frame.contains(point) }) { return hit }
        }
        return NSScreen.main ?? NSScreen.screens[0]
    }

    // MARK: The clock

    private func startTimer(_ seconds: TimeInterval, pausable: Bool) {
        stopTimer()
        clock = TalkRules.Clock(remaining: seconds)
        self.pausable = pausable
        let timer = Timer(timeInterval: Self.step, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.tick() }
        }
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
    }

    /// One step of the running clock; dismisses when it runs out.
    func tick() {
        guard var clock else { return }
        let done = clock.tick(Self.step, hovering: model.hovering, pausable: pausable)
        self.clock = clock
        if done {
            stopTimer()
            model.onDismiss?()
        }
    }

    private func stopTimer() {
        timer?.invalidate()
        timer = nil
        clock = nil
    }
}

// MARK: - Views

/// Glass under Classic look off and where the system allows it, solid
/// otherwise (`LookRules.solid`). The windows never animate, so Reduce Motion
/// has nothing here to still but the bars and the caret.
private struct TalkGlass: ViewModifier {
    let radius: CGFloat
    let allowed: Bool

    func body(content: Content) -> some View {
        content
            .padding(.horizontal, 16)
            .padding(.vertical, 12)
            .frame(width: TalkRules.windowWidth, alignment: .leading)
            .lookGlass(in: RoundedRectangle(cornerRadius: radius, style: .continuous))
            .environment(\.signalGlassAllowed, allowed)
    }
}

/// The pill: the live words, what the hold is doing, or why it stopped.
struct TalkPillView: View {
    @ObservedObject var model: TalkWindowModel
    /// Handed to the bars alone: the pill does not observe it.
    var level: TalkLevel = .shared
    @Environment(\.colorScheme) private var scheme
    @Environment(\.colorSchemeContrast) private var contrast
    @Environment(\.lookOptions) private var look

    var body: some View {
        let state = model.state
        HStack(alignment: .center, spacing: 10) {
            switch state.phase {
            case .listening:
                TalkLevelBars(level: level)
                Text(state.words.isEmpty
                     ? TalkRules.listeningLine
                     : TalkRules.tail(of: state.words,
                                      maxChars: Int(110 / (model.textScale * model.textScale))))
                    .font(model.font(.body))
                    .foregroundStyle(state.words.isEmpty ? Look.muted : Look.text)
                    .lineLimit(2)
                    .truncationMode(.head)
                    .fixedSize(horizontal: false, vertical: true)
            case .starting, .sending, .waiting:
                LoadingLine(text: TalkRules.pillLine(phase: state.phase, words: "",
                                                     message: "", target: state.target),
                            font: model.font(.body),
                            color: Look.muted.color(
                                scheme, moreContrast: contrast == .increased
                                    || look.moreContrast))
            case .empty:
                Image(systemName: "mic")
                    .font(model.font(.body))
                    .foregroundStyle(Look.muted)
                    .accessibilityHidden(true)
                Text(TalkRules.emptyLine)
                    .font(model.font(.body))
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
            default:
                Image(systemName: "exclamationmark.triangle.fill")
                    .font(model.font(.detail))
                    .foregroundStyle(Look.warning)
                    .accessibilityHidden(true)
                Text(state.message)
                    .font(model.font(.body))
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
                if state.offersStart {
                    Spacer(minLength: 4)
                    Button { model.onStart?() } label: {
                        Text(TalkRules.startLabel(state.target))
                            .font(model.font(.body, .semibold))
                    }
                    .buttonStyle(.look(.plain))
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .frame(minHeight: 24)
        .modifier(TalkGlass(radius: 24, allowed: model.glassAllowed))
        .onHover { model.hovering = $0 }
    }
}

/// The bubble: who answers, the first lines of the answer, a × and the one
/// button that opens the chat.
struct TalkBubbleView: View {
    @ObservedObject var model: TalkWindowModel

    static func face(_ target: TalkRules.Target) -> String {
        target == .chief ? "chief" : Cast.leadFaces[0]
    }

    var body: some View {
        let state = model.state
        let asking = state.phase == .asking
        let name = TalkRules.heading(state.target)
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .center, spacing: 8) {
                LookFace(slug: Self.face(state.target),
                         state: asking ? .needsYou : .working, size: 32)
                    .accessibilityHidden(true)
                Text(name)
                    .font(model.font(.strong, .semibold))
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilitySortPriority(3)
                Spacer(minLength: 0)
                Button { model.onDismiss?() } label: {
                    Image(systemName: "xmark")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(Look.muted)
                        .frame(width: Look.Size.small, height: Look.Size.small)
                }
                .buttonStyle(LookBareStyle(shape: Circle()))
                .accessibilityLabel("Dismiss")
                .accessibilitySortPriority(0)
            }
            Text(state.bubble?.text ?? "")
                .font(model.font(.body))
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilitySortPriority(2)
            Button { model.onOpenComm?() } label: {
                Text(asking ? TalkRules.answerLabel(state.target)
                            : TalkRules.openLabel(state.target))
                    .font(model.font(.body, .semibold))
            }
            .buttonStyle(.look(asking ? .outlined : .plain))
            .accessibilitySortPriority(1)
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(name)
        .modifier(TalkGlass(radius: 20, allowed: model.glassAllowed))
        .onHover { model.hovering = $0 }
    }
}
