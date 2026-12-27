import SwiftUI

/// **The frame**: sidebar, toolbar, banners, content, the Chief Agent's
/// column and the Undo toast (`docs/panel-window-contract.md`, *The window's
/// frame*). It arranges slots and decides nothing. A resize redraws it only
/// when it crosses a limit (`WindowLayout.bands`), and nothing here sizes the
/// window from the window.
struct WindowScaffold<Sidebar: View, Toolbar: View, Banners: View,
                      Content: View, Column: View>: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var nav: WindowNav
    @Binding var bands: WindowLayout.Bands
    @Binding var columnWidth: CGFloat
    let columnShown: Bool
    @ViewBuilder let sidebar: () -> Sidebar
    @ViewBuilder let toolbar: () -> Toolbar
    @ViewBuilder let banners: () -> Banners
    @ViewBuilder let content: () -> Content
    @ViewBuilder let column: () -> Column

    @State private var dragStart: CGFloat?
    /// The window's width, no more than `widestSqueeze`.
    @State private var width = WindowLayout.widestSqueeze

    private var dockedWidth: CGFloat {
        WindowLayout.dockedColumn(dragged: columnWidth, window: width,
                                  sidebar: sidebarWidth)
    }

    private var folded: Bool { nav.sidebarFolded || bands.foldSidebar }

    private var scale: CGFloat {
        PanelScale.factor(client.context.settings.panelScale)
    }

    private var sidebarWidth: CGFloat {
        folded
            ? WindowLayout.foldedSidebar(trafficLightsRight: nav.trafficLightsRight,
                                         scale: scale)
            : nav.sidebarWidth
    }

    var body: some View {
        HStack(spacing: 0) {
            sidebar()
                .lookGlass(in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                .padding([.vertical, .leading], WindowLayout.inset)
                .frame(width: sidebarWidth + WindowLayout.inset)
                .overlay(alignment: .trailing) {
                    if !folded { sidebarHandle }
                }
                .zIndex(1)
            VStack(spacing: 0) {
                toolbar()
                    .zIndex(1)
                banners()
                content()
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .stalePicture(client.link)
                    .clipped()
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            if columnShown, !bands.overlayColumn {
                FleetRailDivider(width: $columnWidth,
                                 commit: { PanelPlacement.saveFleetRailWidth($0) },
                                 holds: AgentSide.title(at: nav.spot.place))
                column()
                    .frame(maxHeight: .infinity, alignment: .top)
                    .frame(width: dockedWidth)
                    .environment(\.fleetRailWidth, dockedWidth)
            }
        }
        // What is measured below is what the window offers, never what the
        // row asks for: a page too wide for the floor must still be told so,
        // or the column would stay docked and push the sidebar off screen.
        .frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
        .overlay(alignment: .trailing) {
            if columnShown, bands.overlayColumn { floatingColumn }
        }
        .overlay(alignment: .bottom) { WindowToast() }
        .onGeometryChange(for: CGFloat.self) { proxy in
            Swift.min(proxy.size.width, WindowLayout.widestSqueeze)
        } action: { next in
            if next != width { width = next }
        }
        .onGeometryChange(for: WindowLayout.Bands.self) { proxy in
            WindowLayout.bands(width: proxy.size.width)
        } action: { next in
            if next != bands { bands = next }
        }
    }

    /// The column over the page in a narrow window, with its own close.
    private var floatingColumn: some View {
        let shape = RoundedRectangle(cornerRadius: 16, style: .continuous)
        return VStack(spacing: 0) {
            HStack {
                Spacer()
                Button {
                    nav.toggleColumn(overlay: true)
                } label: {
                    Image(systemName: "xmark")
                        .foregroundStyle(Look.muted)
                        .frame(width: Look.Size.control, height: Look.Size.control)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel("Close " + (AgentSide(nav.spot.place)?.title
                                                ?? "the Chief Agent column"))
            }
            column()
                .frame(maxHeight: .infinity, alignment: .top)
                .environment(\.fleetRailWidth, columnWidth)
        }
        .frame(width: columnWidth)
        .background(shape.fill(Theme.bg))
        .clipShape(shape)
        .overlay(shape.strokeBorder(Look.line, lineWidth: 1).allowsHitTesting(false))
        .shadow(color: .black.opacity(0.35), radius: 18, x: -6)
        .padding(WindowLayout.inset)
    }

    private var sidebarHandle: some View {
        Color.clear
            .frame(width: FleetRailLayout.grabWidth)
            .contentShape(Rectangle())
            .resizableHorizontally()
            .gesture(DragGesture(minimumDistance: 1, coordinateSpace: .global)
                .onChanged { value in
                    let origin = dragStart ?? nav.sidebarWidth
                    if dragStart == nil { dragStart = origin }
                    nav.sidebarWidth = WindowLayout.clampSidebar(origin + value.translation.width)
                }
                .onEnded { _ in
                    dragStart = nil
                    nav.setSidebarWidth(nav.sidebarWidth)
                })
            .accessibilityElement()
            .accessibilityLabel("Sidebar width")
            .accessibilityValue("\(Int(nav.sidebarWidth)) points")
            .accessibilityAdjustableAction { direction in
                switch direction {
                case .increment: nav.setSidebarWidth(nav.sidebarWidth + 20)
                case .decrement: nav.setSidebarWidth(nav.sidebarWidth - 20)
                @unknown default: break
                }
            }
    }
}

/// The window's empty toolbar, put away for full screen.
@MainActor
enum FullScreenToolbar {
    static func set(_ window: NSWindow?, fullScreen: Bool) {
        window?.toolbar?.isVisible = !fullScreen
    }
}

/// The window's one Undo toast, over the frame: the held press
/// (`LookPresses.shared`), or the newest held answer whose card is not on
/// screen (`AskPresses`), whichever is newer. ⌘Z takes back the newest of
/// both, drawn or not.
struct WindowToast: View {
    /// The card whose window draws it; nil on the main window, which steps
    /// aside while a card's window has the keys.
    var card: String? = nil
    @ObservedObject var front: CardWindowFront = .shared
    @ObservedObject var presses: LookPresses = .shared
    @ObservedObject var asks: AskPresses = .shared

    var body: some View {
        Group {
            if front.id != card {
                EmptyView()
            } else if let away = asks.awayHeld,
               presses.current.map({ $0.since <= away.since }) ?? true {
                LookUndoToast(press: LookPresses.Press(id: "ask", words: away.words,
                                                       since: away.since),
                              seconds: asks.seconds, bindsKey: false) { asks.undo(away.key) }
                    .padding(.bottom, 16)
            } else if presses.toastHost.isEmpty, let press = presses.current {
                LookUndoToast(press: press, seconds: presses.seconds, bindsKey: false) {
                    presses.undo()
                }
                .padding(.bottom, 16)
            }
        }
        .background {
            if presses.current != nil || !asks.held.isEmpty {
                LookUndoChord(asks: asks, looks: presses)
            }
        }
    }
}

/// ⌘Z over every held press, unless the person is typing.
struct LookUndoChord: View {
    var asks: AskPresses = .shared
    var looks: LookPresses = .shared

    var body: some View {
        LookChord(character: "z") { typing in
            guard LookDesk.undoTakesCommandZ(typing: typing),
                  asks.held.last != nil || looks.current != nil
            else { return false }
            AskPresses.undoNewest(asks: asks, looks: looks)
            return true
        }
    }
}
