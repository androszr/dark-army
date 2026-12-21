import AppKit
import SwiftUI

/// What the two SwiftUI views read: the controller's state, and whether the
/// pointer is over the bubble (which pauses its reading timer).
@MainActor
final class TalkWindowModel: ObservableObject {
    @Published var state = TalkViewState()
    @Published var hovering = false
    /// False under Classic look (`signalGlassAllowed`); set on every update.
    @Published var glassAllowed = true
    var onDismiss: (() -> Void)?
    var onOpenComm: (() -> Void)?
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

    private let model = TalkWindowModel()
    private weak var client: DaemonClient?

    init(client: DaemonClient? = nil) {
        self.client = client
    }
    private var pill: NSPanel?
    private var bubble: NSPanel?
    private var timer: Timer?
    private var remaining: TimeInterval = 0
    private var pausedFor: TimeInterval = 0
    private var shownPhase = TalkRules.Phase.idle
    private var shownSpeaking = false

    func update(_ state: TalkViewState, anchor: CGRect?) {
        model.state = state
        model.glassAllowed = !(client?.context.settings.classicLook ?? false)
        switch state.phase {
        case .idle:
            close()
        case .reply, .asking:
            hidePill()
            showBubble(anchor: anchor)
            if state.speaking {
                // He is being read aloud: the bubble stays until it ends.
                stopTimer()
            } else if shownPhase != state.phase || shownSpeaking {
                let chars = state.bubble?.text.count ?? 0
                startTimer(TalkRules.readingSeconds(chars: chars), pausable: true)
            }
        case .empty, .refused:
            hideBubble()
            showPill(anchor: anchor)
            if shownPhase != state.phase {
                let chars = state.phase == .refused ? state.message.count : 0
                startTimer(TalkRules.refusalHoldSeconds(chars: chars), pausable: false)
            }
        case .listening, .starting, .sending, .waiting:
            hideBubble()
            stopTimer()
            showPill(anchor: anchor)
        }
        shownPhase = state.phase
        shownSpeaking = state.speaking
    }

    func close() {
        stopTimer()
        hidePill()
        hideBubble()
        shownPhase = .idle
        shownSpeaking = false
        model.state = TalkViewState()
    }

    // MARK: Windows

    private func showPill(anchor: CGRect?) {
        let panel = pill ?? makePanel(TalkPillView(model: model))
        pill = panel
        place(panel, anchor: anchor)
        panel.orderFrontRegardless()
    }

    private func showBubble(anchor: CGRect?) {
        let panel = bubble ?? makePanel(TalkBubbleView(model: model))
        bubble = panel
        place(panel, anchor: anchor)
        panel.orderFrontRegardless()
        // Escape is borrowed machine-wide only while this window is up.
        TalkHotKey.shared.registerEscape()
    }

    private func hidePill() {
        pill?.orderOut(nil)
    }

    private func hideBubble() {
        bubble?.orderOut(nil)
        TalkHotKey.shared.unregisterEscape()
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
        remaining = seconds
        pausedFor = 0
        let step: TimeInterval = 0.25
        let timer = Timer(timeInterval: step, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self else { return }
                if pausable && TalkRules.shouldPause(hovering: self.model.hovering,
                                                     pausedFor: self.pausedFor) {
                    self.pausedFor += step
                    return
                }
                self.remaining -= step
                if self.remaining <= 0 {
                    self.stopTimer()
                    self.model.onDismiss?()
                }
            }
        }
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
    }

    private func stopTimer() {
        timer?.invalidate()
        timer = nil
    }
}

// MARK: - Views

private struct TalkSurface<Content: View>: View {
    var allowed = true
    @ViewBuilder var content: Content

    var body: some View {
        content
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .frame(width: TalkRules.windowWidth, alignment: .leading)
            .signalGlass(in: RoundedRectangle(cornerRadius: 12, style: .continuous),
                         fallback: Theme.raised, fallbackStroke: Theme.line)
            .environment(\.signalGlassAllowed, allowed)
    }
}

/// The pill: the live words, or what the hold is doing.
struct TalkPillView: View {
    @ObservedObject var model: TalkWindowModel

    var body: some View {
        let state = model.state
        TalkSurface(allowed: model.glassAllowed) {
            HStack(alignment: .top, spacing: 8) {
                Circle()
                    .fill(Theme.accent)
                    .frame(width: 8, height: 8)
                    .padding(.top, 5)
                    .accessibilityHidden(true)
                switch state.phase {
                case .listening:
                    Text(state.words.isEmpty
                         ? TalkRules.listeningLine
                         : TalkRules.tail(of: state.words))
                        .font(Theme.Text.body.prose())
                        .foregroundStyle(state.words.isEmpty ? Theme.muted : Theme.text)
                        .lineLimit(2)
                case .starting, .sending, .waiting:
                    LoadingLine(text: TalkRules.pillLine(phase: state.phase, words: "",
                                                         message: "", target: state.target),
                                font: Theme.Text.body.prose())
                case .empty:
                    Text(TalkRules.emptyLine)
                        .font(Theme.Text.body.prose())
                        .foregroundStyle(Theme.muted)
                default:
                    Text(state.message)
                        .font(Theme.Text.body.prose())
                        .foregroundStyle(Theme.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }
}

/// The bubble: the first lines of the answer, **Open Comm** and a ×.
struct TalkBubbleView: View {
    @ObservedObject var model: TalkWindowModel

    var body: some View {
        let bubble = model.state.bubble
        TalkSurface(allowed: model.glassAllowed) {
            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Text(TalkRules.heading(model.state.target))
                        .font(Theme.Text.meta.mono())
                        .foregroundStyle(Theme.muted)
                    if model.state.speaking {
                        Image(systemName: "speaker.wave.2")
                            .font(Theme.Text.meta.mono())
                            .foregroundStyle(Theme.muted)
                            .accessibilityHidden(true)
                        Text(CommChat.speakingLine)
                            .font(Theme.Text.meta.mono())
                            .foregroundStyle(Theme.muted)
                    }
                    Spacer(minLength: 0)
                    Button { model.onDismiss?() } label: {
                        Text("×")
                            .font(Theme.Text.title.prose())
                            .foregroundStyle(Theme.muted)
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .accessibilityLabel("Dismiss")
                }
                Text(bubble?.text ?? "")
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
                Button { model.onOpenComm?() } label: {
                    Text(TalkRules.openLabel(model.state.target))
                        .font(Theme.Text.meta.mono())
                        .foregroundStyle(Theme.accent)
                }
                .buttonStyle(.plain)
                .clickable()
            }
        }
        .onHover { model.hovering = $0 }
    }
}
