import AppKit
import SwiftUI

/// One on/off chip in the board's project-switch row. Shape borrowed from
/// the rail's tab chips; ink and type from `Theme`, because this is board
/// chrome, not the fleet. With `onRemove` it carries a small × after the
/// name — a second button beside the first, never inside it, so a press on
/// the × can never also toggle the chip.
struct ProjectSwitchChip: View {
    let title: String
    let on: Bool
    var onRemove: (() -> Void)? = nil
    let action: () -> Void

    var body: some View {
        HStack(spacing: 0) {
            Button(action: action) {
                Text(title)
                    .font(Theme.mono(11, weight: on ? .semibold : .regular))
                    .lineLimit(1)
                    .padding(.leading, 8)
                    .padding(.trailing, onRemove == nil ? 8 : 4)
                    .padding(.vertical, 3)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .clickable()
            if let onRemove {
                Button(action: onRemove) {
                    Text("×")
                        .font(Theme.mono(11))
                        .padding(.trailing, 6)
                        .padding(.leading, 2)
                        .padding(.vertical, 3)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel("Remove \(title) from the board's list")
            }
        }
        .background(
            RoundedRectangle(cornerRadius: Theme.corner)
                .fill(on ? Theme.card : Color.clear)
        )
        .overlay(
            RoundedRectangle(cornerRadius: Theme.corner)
                .stroke(on ? Theme.hair : Theme.rule)
        )
        .foregroundStyle(on ? Theme.phosphor : Theme.faint)
    }
}

/// Projects as a row of on/off chips under the identity bar. ALL is pinned
/// outside the scrolling region so the way back from a selection that hides
/// everything is never off-screen, and the + beside it lists every enrolled
/// project the strip does not show: picking one adds it. Each project chip's
/// × asks first, then takes the project off the strip — its cards stay
/// under ALL, and nothing is started, closed or moved.
struct ProjectSwitchStrip: View {
    @ObservedObject var board: BoardState
    let names: [String]
    var roots: [String: String] = [:]
    var addable: [BoardProject] = []
    var client: DaemonClient? = nil
    @State private var gate = StripPanGate()
    @State private var pendingRemoval: BoardProject?
    @State private var refusal = ""

    var body: some View {
        HStack(spacing: 8) {
            ProjectSwitchChip(
                title: "ALL",
                on: projectFilterShowsAll(selected: board.projectFilter,
                                          allNames: names)
            ) {
                board.clearProjectFilter()
            }
            if client != nil {
                addMenu
            }
            Rectangle().fill(Theme.rule).frame(width: 1, height: 16)
            PanScroller(gate: gate) { chipRow }
                .frame(maxWidth: .infinity)
        }
        .padding(.horizontal, 14)
        .frame(height: PanelMetrics.projectSwitches)
        .alert(removalTitle, isPresented: removalShown, presenting: pendingRemoval) { project in
            Button("Remove", role: .destructive) {
                send(project, show: false)
            }
            Button("Cancel", role: .cancel) {}
        } message: { _ in
            Text("Its cards stay on the board under ALL, and nothing running is stopped. Use + to bring it back.")
        }
        .alert("Dark Army did not change the list", isPresented: refusalShown) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(refusal)
        }
    }

    /// The + menu: every enrolled project not on the strip, by name.
    private var addMenu: some View {
        Menu {
            if addable.isEmpty {
                Text("Every enrolled project is already on the board")
            } else {
                ForEach(addable) { project in
                    Button(project.name.isEmpty ? project.root : project.name) {
                        send(project, show: true)
                    }
                }
            }
        } label: {
            Text("+")
                .font(Theme.mono(12, weight: .semibold))
                .padding(.horizontal, 7)
                .padding(.vertical, 2)
                .overlay(
                    RoundedRectangle(cornerRadius: Theme.corner)
                        .stroke(Theme.rule)
                )
                .foregroundStyle(Theme.phosphor)
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .clickable()
        .accessibilityLabel("Show another project on the board")
    }

    private var chipRow: some View {
        HStack(spacing: 6) {
            ForEach(projectSwitchRows(selected: board.projectFilter,
                                      allNames: names),
                    id: \.name) { item in
                ProjectSwitchChip(title: item.title, on: item.ticked,
                                  onRemove: removeAction(for: item.name)) {
                    guard !gate.suppressesToggle else { return }
                    guard let name = item.name else { return }
                    board.toggleProjectFilter(name)
                }
            }
        }
        .fixedSize(horizontal: true, vertical: true)
    }

    /// A × only on a chip the daemon lists with a folder, and only where
    /// there is a client to send it through.
    private func removeAction(for name: String?) -> (() -> Void)? {
        guard client != nil, let name, let root = roots[name] else { return nil }
        return {
            guard !gate.suppressesToggle else { return }
            pendingRemoval = BoardProject(name: name, root: root)
        }
    }

    private var removalTitle: String {
        "Remove \(pendingRemoval?.name ?? "this project") from the board?"
    }

    private var removalShown: Binding<Bool> {
        Binding(get: { pendingRemoval != nil },
                set: { if !$0 { pendingRemoval = nil } })
    }

    private var refusalShown: Binding<Bool> {
        Binding(get: { !refusal.isEmpty }, set: { if !$0 { refusal = "" } })
    }

    private func send(_ project: BoardProject, show: Bool) {
        guard let client else { return }
        let name = project.name
        Task { @MainActor in
            let result = await client.boardSetProjectShown(root: project.root, show: show)
            if !result.ok {
                refusal = result.detail.isEmpty
                    ? "The change to \(name) was refused." : result.detail
            } else if !show, board.projectFilter.contains(name) {
                // A removed project's tick would otherwise linger as a
                // stale chip; take it off with the chip.
                board.toggleProjectFilter(name)
            }
        }
    }
}

/// Press-vs-pan threshold for the switch row. A reference box so nothing
/// here invalidates a `@State` and re-renders the strip mid-drag. The 4pt
/// threshold is enforced in exactly one place — `note(dx:)` — and that same
/// call both starts the pan and latches the suppression, so "did we pan"
/// cannot have two answers. Only `dx` is measured; a vertical drag is not
/// a pan and must not suppress a press.
final class StripPanGate {
    static let threshold: CGFloat = 4
    private(set) var panning = false
    private(set) var suppressesToggle = false

    /// True once `|dx| >= threshold`, then latched: a later 1pt note keeps
    /// panning rather than un-beginning when the pointer drifts back.
    func note(dx: CGFloat) -> Bool {
        if panning { return true }
        guard abs(dx) >= Self.threshold else { return false }
        panning = true
        suppressesToggle = true
        return true
    }

    /// Stops panning, keeps suppression. The mouse-up that fires a SwiftUI
    /// `Button` is dispatched in the same runloop turn as the recognizer's
    /// `.ended`, so clearing here would let a 40pt drag ending over a chip
    /// toggle it.
    func end() {
        panning = false
    }

    func release() {
        suppressesToggle = false
    }

    func reset() {
        panning = false
        suppressesToggle = false
    }
}

/// Horizontal `NSScrollView` wrapper that pans by dragging. Wheel and
/// trackpad scrolling come with the scroll view; the pan recognizer is
/// what makes a grab follow the pointer. Floor is macOS 14, so the
/// SwiftUI point-accurate scroll API is not available.
struct PanScroller<Content: View>: NSViewRepresentable {
    let gate: StripPanGate
    let content: Content

    init(gate: StripPanGate, @ViewBuilder content: () -> Content) {
        self.gate = gate
        self.content = content()
    }

    func makeCoordinator() -> Coordinator {
        Coordinator(gate: gate)
    }

    func makeNSView(context: Context) -> NSScrollView {
        let scroll = NSScrollView()
        scroll.drawsBackground = false
        scroll.hasHorizontalScroller = false
        scroll.hasVerticalScroller = false
        scroll.horizontalScrollElasticity = .allowed
        scroll.verticalScrollElasticity = .none
        let hosting = NSHostingView(rootView: content)
        hosting.sizingOptions = .intrinsicContentSize
        scroll.documentView = hosting
        sizeDocument(hosting, in: scroll)
        let pan = NSPanGestureRecognizer(
            target: context.coordinator,
            action: #selector(Coordinator.panned(_:)))
        pan.delaysPrimaryMouseButtonEvents = false
        scroll.addGestureRecognizer(pan)
        context.coordinator.scrollView = scroll
        return scroll
    }

    func updateNSView(_ scroll: NSScrollView, context: Context) {
        context.coordinator.gate = gate
        context.coordinator.scrollView = scroll
        guard let hosting = scroll.documentView as? NSHostingView<Content> else {
            return
        }
        hosting.sizingOptions = .intrinsicContentSize
        hosting.rootView = content
        hosting.invalidateIntrinsicContentSize()
        sizeDocument(hosting, in: scroll)
    }

    /// Width is the chips' own size, never the clip's. A hosting view
    /// without `.intrinsicContentSize` reports none, Auto Layout sizes the
    /// document to the clip, `maxX` is 0, and the row neither pans nor
    /// overflows. Height still follows the clip, as the strip's constant.
    private func sizeDocument(_ hosting: NSHostingView<Content>,
                              in scroll: NSScrollView) {
        let intrinsic = hosting.intrinsicContentSize
        let clipHeight = scroll.contentView.bounds.height
        hosting.frame.size = NSSize(
            width: max(intrinsic.width, 0),
            height: clipHeight > 0 ? clipHeight : max(intrinsic.height, 0))
    }

    final class Coordinator: NSObject {
        var gate: StripPanGate
        weak var scrollView: NSScrollView?
        private var origin: NSPoint = .zero

        init(gate: StripPanGate) {
            self.gate = gate
        }

        @objc func panned(_ recognizer: NSPanGestureRecognizer) {
            guard let scrollView else { return }
            switch recognizer.state {
            case .began:
                origin = scrollView.contentView.bounds.origin
            case .changed:
                let dx = recognizer.translation(in: scrollView).x
                guard gate.note(dx: dx) else { return }
                let documentWidth = scrollView.documentView?.frame.width ?? 0
                let clipWidth = scrollView.contentView.bounds.width
                let maxX = max(0, documentWidth - clipWidth)
                let x = min(max(origin.x - dx, 0), maxX)
                scrollView.contentView.scroll(to: NSPoint(x: x, y: 0))
                scrollView.reflectScrolledClipView(scrollView.contentView)
            case .ended, .cancelled, .failed:
                gate.end()
                DispatchQueue.main.async { [gate] in
                    gate.release()
                }
            default:
                break
            }
        }
    }
}
