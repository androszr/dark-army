import AppKit
import SwiftUI

enum HardRulesWindowMetrics {
    static let minWidth: CGFloat = 640
    static let minHeight: CGFloat = 560
}

@MainActor
final class HardRulesWindowState: ObservableObject {
    @Published var root = ""
    @Published var label = ""
    @Published var report = HardRulesReport()
    @Published var loading = false
    @Published var detail = ""

    /// Switch project: drop the previous list before the new fetch lands.
    func retarget(root: String, label: String) {
        self.root = root
        self.label = label
        report = HardRulesReport()
        loading = false
        detail = ""
    }
}

struct HardRulesWindowRoot: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var state: HardRulesWindowState

    var body: some View {
        HardRulesView(client: client, state: state)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Theme.bg)
            .preferredColorScheme(.dark)
    }
}

/// The list: the daemon's line, then the rules grouped under **Only asked
/// for**, **Enforced** and **Left to judgement**, each with where it was
/// written (`CLAUDE.md:42`, mono) and what keeps it, in words. Fetches when
/// the window is pointed at a root and on Refresh; no clock. A warning, never
/// a gate.
struct HardRulesView: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var state: HardRulesWindowState

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 10) {
                Text(state.root)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .textSelection(.enabled)
                Spacer(minLength: 0)
                Button("Refresh") {
                    Task { await Self.load(client: client, state: state) }
                }
                .buttonStyle(.plain)
                .font(Theme.mono(11, weight: .semibold))
                .foregroundStyle(Theme.dim)
                .disabled(state.loading)
                .clickable(!state.loading)
            }
            if !state.report.line.isEmpty {
                Text(state.report.line)
                    .font(Theme.mono(13, weight: .semibold))
                    .foregroundStyle(state.report.proseOnlyCount > 0
                                     ? Theme.amber : Theme.phosphorBright)
                    .textSelection(.enabled)
            }
            if !state.detail.isEmpty {
                Text(state.detail)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.amber)
                    .textSelection(.enabled)
            }
            if state.loading && state.report.rules.isEmpty {
                LoadingLine(text: "loading…", font: Theme.mono(12), color: Theme.dim)
            }
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 8) {
                    ForEach(state.report.groups, id: \.group.rawValue) { entry in
                        Text(entry.group.heading)
                            .font(Theme.mono(12, weight: .semibold))
                            .foregroundStyle(entry.group == .proseOnly
                                             ? Theme.amber : Theme.phosphor)
                            .padding(.top, 8)
                        ForEach(entry.rules) { rule in
                            ruleRow(rule)
                        }
                    }
                    if state.report.truncated {
                        Text(HardRulesReport.truncatedLine)
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.dim)
                            .padding(.top, 8)
                    }
                }
            }
        }
        .padding(16)
        .background(Theme.bg)
        .task(id: state.root) {
            await Self.load(client: client, state: state)
        }
    }

    @ViewBuilder
    private func ruleRow(_ rule: HardRule) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(rule.text)
                .font(Theme.mono(12))
                .foregroundStyle(Theme.phosphorBright)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 8) {
                Text(rule.source)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                Text(rule.how)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
            }
        }
        .padding(.bottom, 4)
    }

    static func load(client: DaemonClient, state: HardRulesWindowState) async {
        let root = state.root
        guard !root.isEmpty else { return }
        await MainActor.run {
            state.loading = true
            state.detail = ""
        }
        let fetched = await client.hardRulesReport(root: root)
        await MainActor.run {
            // A fetch for a root the window has since left never lands.
            guard state.root == root else { return }
            state.loading = false
            guard let report = fetched else {
                state.detail = HardRulesReport.fetchFailedLine
                return
            }
            state.report = report
            state.detail = report.available ? "" : HardRulesReport.unavailableLine
        }
    }
}

/// One reused Hard rules window. `CardWindowController`'s shape: retarget by
/// root, never a second window; `forceClose` from hide and windowWillClose.
@MainActor
final class HardRulesWindowController: NSObject, NSWindowDelegate {
    private let client: DaemonClient
    let state = HardRulesWindowState()
    private var window: NSWindow?
    private var isClosing = false
    private var placed = false
    private var scaleHost: ScaleHostView?

    var onOcclusionChange: (() -> Void)?
    var screenHint: (() -> NSScreen?)?

    init(client: DaemonClient) {
        self.client = client
        super.init()
    }

    func present(root: String, via: String) {
        let label = client.snapshot.enrollment.enrolled.first {
            $0.root == root
        }?.label ?? URL(fileURLWithPath: root).lastPathComponent
        state.retarget(root: root, label: label)
        // Counted, never worded: where it opened from and how many checkable
        // rules the daemon's last measurement called only asked for.
        let gaps = client.snapshot.enrollment.readiness?.summary(for: root)?
            .rules?.proseOnly ?? 0
        PanelAnalytics.track("hard_rules_opened", [
            "via": via, "prose_only": min(max(gaps, 0), 1000)])
        let win = ensureWindow()
        win.title = "Hard rules — \(label.isEmpty ? root : label)"
        if win.isMiniaturized { win.deminiaturize(nil) }
        if !placed { placeCentred(win) } else { reclamp(win) }
        placed = true
        win.makeKeyAndOrderFront(nil)
        Task { await HardRulesView.load(client: client, state: state) }
    }

    @discardableResult
    private func ensureWindow() -> NSWindow {
        if let window { return window }
        let win = NSWindow(
            contentRect: NSRect(x: 0, y: 0,
                                width: HardRulesWindowMetrics.minWidth,
                                height: HardRulesWindowMetrics.minHeight),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered, defer: false)
        win.identifier = NSUserInterfaceItemIdentifier("bob-hard-rules")
        let hosting = NSHostingView(
            rootView: HardRulesWindowRoot(client: client, state: state).signalLook(client))
        let host = ScaleHostView(hosting: hosting)
        scaleHost = host
        win.contentView = host
        win.delegate = self
        win.level = .normal
        win.isReleasedWhenClosed = false
        let factor = PanelScale.factor(client.context.settings.panelScale)
        host.factor = factor
        setContentMinSize(win, factor: factor)
        win.backgroundColor = Theme.nsBg
        win.isOpaque = true
        win.collectionBehavior = [.moveToActiveSpace]
        win.appearance = NSAppearance(named: .darkAqua)
        window = win
        return win
    }

    private func placeCentred(_ win: NSWindow) {
        guard let screen = screenHint?() ?? win.screen ?? NSScreen.main else { return }
        let visible = screen.visibleFrame
        let factor = PanelScale.factor(client.context.settings.panelScale)
        let size = NSSize(width: HardRulesWindowMetrics.minWidth * factor,
                          height: HardRulesWindowMetrics.minHeight * factor)
        let frame = NSRect(x: (visible.midX - size.width / 2).rounded(),
                           y: (visible.midY - size.height / 2).rounded(),
                           width: size.width, height: size.height)
        win.setFrame(PanelPlacement.clamped(frame, to: visible, scale: factor),
                     display: false)
    }

    private func reclamp(_ win: NSWindow) {
        guard let screen = win.screen ?? NSScreen.main else { return }
        let factor = PanelScale.factor(client.context.settings.panelScale)
        var frame = win.frame
        let minW = HardRulesWindowMetrics.minWidth * factor
        let minH = HardRulesWindowMetrics.minHeight * factor
        frame.size.width = max(frame.width, minW)
        frame.size.height = max(frame.height, minH)
        let clamped = PanelPlacement.clamped(frame, to: screen.visibleFrame,
                                             scale: factor)
        if clamped != win.frame { win.setFrame(clamped, display: win.isVisible) }
    }

    func applyScale(_ percent: Int) {
        let factor = PanelScale.factor(percent)
        let changed = (scaleHost?.factor ?? -1) != factor
        guard changed else { return }
        scaleHost?.factor = factor
        guard let win = window else { return }
        setContentMinSize(win, factor: factor)
        if win.isVisible || placed { reclamp(win) }
    }

    private func setContentMinSize(_ win: NSWindow, factor: CGFloat) {
        let wanted = NSSize(width: HardRulesWindowMetrics.minWidth * factor,
                            height: HardRulesWindowMetrics.minHeight * factor)
        let visible = (screenHint?() ?? win.screen ?? NSScreen.main)?
            .visibleFrame.size ?? wanted
        win.contentMinSize = PanelScale.cappedContentMinSize(wanted, visible: visible)
    }

    func owns(_ candidate: NSWindow?) -> Bool {
        guard let candidate, let window else { return false }
        return candidate === window
    }

    var isKey: Bool { window?.isKeyWindow == true }

    var isVisiblyOnScreen: Bool {
        guard let window, window.isVisible else { return false }
        return window.occlusionState.contains(.visible)
    }

    func forceClose() {
        close()
    }

    private func close() {
        guard let window else { return }
        isClosing = true
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.close()
        isClosing = false
    }

    func windowWillClose(_ notification: System.Notification) {
        _ = notification
        onOcclusionChange?()
    }

    func windowDidChangeOcclusionState(_ notification: System.Notification) {
        _ = notification
        onOcclusionChange?()
    }

    func windowDidMiniaturize(_ notification: System.Notification) {
        _ = notification
        onOcclusionChange?()
    }

    func windowDidDeminiaturize(_ notification: System.Notification) {
        _ = notification
        onOcclusionChange?()
    }
}
