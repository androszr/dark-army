import AppKit
import SwiftUI

/// One thing from the Library, for the window of its own.
enum LibraryItem: Equatable {
    case plan(PlanRow)
    case report(String)
    case note(NoteID)
    /// A project's hard rules, by root.
    case rules(String)
    /// A link sent to Magpie, by its id.
    case link(String)

    var source: LibrarySource {
        switch self {
        case .plan: return .plans
        case .report: return .reports
        case .note: return .knowledge
        case .rules: return .rules
        case .link: return .magpie
        }
    }
}

extension LibraryState {
    /// Shows one item here, with what the page already holds of it: the text,
    /// the words being edited and the presses that landed. The press ids are
    /// the page's own, so one item is never pressed twice.
    func adopt(_ item: LibraryItem, from page: LibraryState) {
        leaveEdit()
        show(item.source)
        switch item {
        case .plan(let row):
            choose(plan: row)
            if page.chosenPlan?.path == row.path { planDocument = page.planDocument }
        case .report(let path):
            reports.index = page.reports.index
            choose(report: path)
            if page.chosenReport == path { report = page.report }
        case .note(let note):
            notes[note.root] = page.notes[note.root] ?? notes[note.root]
            drafts[note] = page.drafts[note] ?? drafts[note]
            kept[note] = page.kept[note]
            choose(note: note)
            if page.editing == note { edit(note) }
        case .rules(let root):
            rules[root] = page.rules[root] ?? rules[root]
            asked.formUnion(page.asked)
            chosenRules = root
        case .link(let id):
            chosenLink = id
        }
        take(landedOn: page)
        refresh()
    }
}

struct LibraryWindowRoot: View {
    @ObservedObject var state: LibraryState
    @ObservedObject var client: DaemonClient
    var reads = true
    var now = Date()
    let onOpenCard: (BoardCard) -> Void
    let onShowOnBoard: (BoardCard) -> Void
    let onRules: (String) -> Void

    private var key: String {
        "\(state.reload)\u{1}\(state.chosenNote?.root ?? "")\u{1}\(state.chosenRules)"
    }

    var body: some View {
        LibraryReader(state: state, client: client, reads: reads, now: now,
                      onOpenCard: onOpenCard, onShowOnBoard: onShowOnBoard,
                      onEditing: { _ in },
                      onRules: onRules)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .background(Look.canvas)
            .overlay(alignment: .bottom) { WindowToast(presses: state.presses) }
            .task(id: "\(state.source.rawValue)\u{1}\(key)") {
                guard reads else { return }
                switch state.source {
                case .knowledge:
                    await state.loadNotes([state.chosenNote?.root].compactMap { $0 }) {
                        await client.knowledgeReport(root: $0)
                    }
                case .rules:
                    await state.loadRules(state.chosenRules) {
                        await client.hardRulesReport(root: $0)
                    }
                default: break
                }
            }
    }
}

/// One reused Library window: it shows one plan, report, note, project's hard
/// rules or link, never a second window; both hide paths of the main window
/// close it.
@MainActor
final class LibraryWindowController: NSObject, NSWindowDelegate {
    static let minWidth: CGFloat = 560
    static let minHeight: CGFloat = 480

    private let client: DaemonClient
    let state: LibraryState
    private(set) var window: NSWindow?
    private var placed = false
    private var scaleHost: ScaleHostView?

    var onOcclusionChange: (() -> Void)?
    var screenHint: (() -> NSScreen?)?
    var onOpenCard: (BoardCard) -> Void = { _ in }
    var onShowOnBoard: (BoardCard) -> Void = { _ in }

    init(client: DaemonClient, presses: LookPresses? = nil) {
        self.client = client
        self.state = LibraryState(source: .plans, presses: presses, isPage: false)
        super.init()
    }

    /// `front` false builds the window without putting it on screen (a test).
    func present(_ item: LibraryItem, from page: LibraryState, front: Bool = true) {
        state.adopt(item, from: page)
        let win = ensureWindow()
        win.title = title(item)
        if win.isMiniaturized { win.deminiaturize(nil) }
        if !placed { placeCentred(win) } else { reclamp(win) }
        placed = true
        if front { win.makeKeyAndOrderFront(nil) }
    }

    private func title(_ item: LibraryItem) -> String {
        switch item {
        case .plan(let row): return row.displayTitle
        case .report(let path):
            let row = state.reports.index.rows.first { $0.path == path }
            return row.map { $0.title.isEmpty ? $0.question : $0.title } ?? "Scout report"
        case .note(let note):
            return "Knowledge — \(LibraryProject.named(note.root, in: client.snapshot).name)"
        case .rules(let root):
            return "Hard rules — \(LibraryProject.named(root, in: client.snapshot).name)"
        case .link: return "Magpie link"
        }
    }

    /// Escape leaves the note being edited and nothing else; otherwise it
    /// closes the window. True when the key was taken.
    func take(keyCode: UInt16, modified: Bool) -> Bool {
        guard keyCode == 53, !modified else { return false }
        if state.editing != nil { state.leaveEdit() } else { close() }
        return true
    }

    @discardableResult
    private func ensureWindow() -> NSWindow {
        if let window { return window }
        let win = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: Self.minWidth, height: Self.minHeight),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered, defer: false)
        win.identifier = NSUserInterfaceItemIdentifier("dark-army-library")
        let hosting = NSHostingView(
            rootView: LibraryWindowRoot(
                state: state, client: client,
                onOpenCard: { [weak self] in self?.onOpenCard($0) },
                onShowOnBoard: { [weak self] in self?.onShowOnBoard($0) },
                onRules: { [weak self] root in
                    guard let self else { return }
                    self.present(.rules(root), from: self.state)
                })
                .signalLook(client))
        let host = ScaleHostView(hosting: hosting)
        scaleHost = host
        win.contentView = host
        win.delegate = self
        win.level = .normal
        win.isReleasedWhenClosed = false
        let factor = PanelScale.factor(client.context.settings.panelScale)
        host.factor = factor
        setContentMinSize(win, factor: factor)
        win.appearance = NSAppearance(named: .darkAqua)
        win.collectionBehavior = [.moveToActiveSpace]
        window = win
        return win
    }

    private func placeCentred(_ win: NSWindow) {
        guard let screen = screenHint?() ?? win.screen ?? NSScreen.main else { return }
        let visible = screen.visibleFrame
        let factor = PanelScale.factor(client.context.settings.panelScale)
        let size = NSSize(width: 720 * factor, height: 720 * factor)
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
        frame.size.width = max(frame.width, Self.minWidth * factor)
        frame.size.height = max(frame.height, Self.minHeight * factor)
        let clamped = PanelPlacement.clamped(frame, to: screen.visibleFrame, scale: factor)
        if clamped != win.frame { win.setFrame(clamped, display: win.isVisible) }
    }

    func applyScale(_ percent: Int) {
        let factor = PanelScale.factor(percent)
        guard (scaleHost?.factor ?? -1) != factor else { return }
        scaleHost?.factor = factor
        guard let win = window else { return }
        setContentMinSize(win, factor: factor)
        if win.isVisible || placed { reclamp(win) }
    }

    private func setContentMinSize(_ win: NSWindow, factor: CGFloat) {
        let wanted = NSSize(width: Self.minWidth * factor, height: Self.minHeight * factor)
        let visible = (screenHint?() ?? win.screen ?? NSScreen.main)?.visibleFrame.size ?? wanted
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

    func forceClose() { close() }

    private func close() {
        guard let window else { return }
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.close()
    }

    func windowWillClose(_ notification: System.Notification) {
        _ = notification
        // Changed words are kept for the note, as leaving an edit keeps them.
        state.leaveEdit()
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
