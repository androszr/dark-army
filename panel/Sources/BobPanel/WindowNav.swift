import SwiftUI

/// **The one owner of where the window is** (`docs/panel-window-contract.md`,
/// *The window's frame*). The place, the agent opened on it, the way back and
/// forward, and what the frame remembers. No view keeps its own open or
/// closed flag for a place; it asks here and moves through here.
@MainActor
final class WindowNav: ObservableObject {
    @Published private(set) var spot = WindowSpot(.dashboard) {
        didSet {
            if let agent = spot.agent {
                lastAgent = agent
            } else if spot.place != oldValue.place {
                lastAgent = nil
            }
        }
    }
    /// The agent last open on this place, so the Agents page comes back to
    /// its row; another place forgets it.
    private(set) var lastAgent: String?
    @Published private(set) var trail = WindowTrail()
    /// Steps on every move a person made, so the opening's second question
    /// stands aside for a press made meanwhile.
    private(set) var moves = 0
    @Published var column: ChiefColumnState
    @Published var sidebarFolded: Bool
    @Published var sidebarWidth: CGFloat
    /// The toolbar is narrow and draws no search field (`WindowToolbar`).
    var toolbarCompact = false
    /// Why a Chief or Support Agents open was refused, per place.
    @Published var agentNotes: [WindowPlace: String] = [:]
    /// `moves` when the window left the screen; a launch starts away.
    private var awayAt: Int? = 0
    private var onScreen = false
    /// The close / minimise / zoom buttons' right edge in window points,
    /// measured by the app delegate.
    @Published var trafficLightsRight: CGFloat = 71
    /// Whether the snapshot still lists an agent; back and forward skip the
    /// ones it does not.
    var isListed: (String) -> Bool = { _ in true }
    /// Whether an agent's place still has its conversation; back and forward
    /// skip the ones that do not.
    var isOpen: (WindowPlace) -> Bool = { _ in true }
    /// What the menus may grey out, published by the panel.
    var commandState = WindowCommandState()
    /// ⇧⌘M: the Dashboard's Map opens expanded.
    @Published var mapAsked = false

    init() {
        column = PanelPlacement.chiefColumnState()
        sidebarFolded = PanelPlacement.sidebarFolded()
        sidebarWidth = PanelPlacement.sidebarWidth()
    }

    var canBack: Bool { !trail.backStack.isEmpty }
    var canForward: Bool { !trail.forwardStack.isEmpty }

    /// Pressing the place you are on does nothing.
    func go(_ place: WindowPlace, via: PanelVia? = nil) {
        move(to: WindowSpot(place), via: via)
    }

    func openAgent(_ id: String, via: PanelVia? = nil) {
        guard id != spot.agent else { return }
        move(to: WindowSpot(spot.place, agent: id), via: via)
    }

    /// Open an agent over another place than the one on show.
    func openAgent(_ id: String, on place: WindowPlace, via: PanelVia? = nil) {
        move(to: WindowSpot(place, agent: id), via: via)
    }

    /// The sidebar's lit row follows a conversation picked inside the view:
    /// no move, nothing on the trail.
    func follow(_ place: WindowPlace) {
        if place != spot.place { spot = WindowSpot(place, agent: spot.agent) }
    }

    /// Closing is not a visit: the spot closed leaves the trail, so neither
    /// Escape nor Back opens it again. `byPerson` is false for a
    /// conversation that ended by itself: that is no move of a person's.
    func closeAgent(byPerson: Bool = true) {
        guard spot.agent != nil else { return }
        if byPerson { moves += 1 }
        let closed = spot
        trail.close(closed, showing: WindowSpot(closed.place))
        column.overlayOpen = false
        spot = WindowSpot(closed.place)
    }

    /// Escape's last rung: Back, else off a page to the Board. On the
    /// Dashboard or the Board with nowhere behind, nothing: going to the
    /// Board would leave a step for the next Escape to walk back.
    func escapeBack() {
        if canBack {
            back()
        } else if spot.place != .dashboard, spot.place != .board {
            go(.board)
        }
    }

    func back() {
        if let target = trail.back(from: spot, live: isListed, open: isOpen) {
            arrive(target, via: .back)
        }
    }

    func forward() {
        if let target = trail.forward(from: spot, live: isListed, open: isOpen) {
            arrive(target, via: .back)
        }
    }

    /// The window left the screen (hidden, closed, minimised or covered).
    /// Moves from now on were asked for by somebody.
    func noteAway() {
        guard onScreen else { return }
        onScreen = false
        awayAt = moves
    }

    func noteSeen() { onScreen = true }

    /// A menu press: asked for, wherever it leaves the window.
    func noteAsked() { moves += 1 }

    /// The window came back on screen: the opening rule, unless a banner, a
    /// card, the talk bubble or a menu press moved it meanwhile. Answers
    /// whether one did.
    @discardableResult
    func openOnShow(needs: Int) -> Bool {
        let asked = awayAt.map { moves != $0 } ?? false
        awayAt = nil
        if !asked { open(at: WindowOpening.place(atLaunch: false, needs: needs, last: spot)) }
        return asked
    }

    /// The window's opening (`WindowOpening`): not a person's move, though
    /// the old spot goes on the trail.
    func open(at target: WindowSpot) {
        guard target != spot else { return }
        trail.visit(from: spot, to: target)
        spot = target
    }

    private func move(to target: WindowSpot, via: PanelVia?) {
        moves += 1
        guard target != spot else { return }
        trail.visit(from: spot, to: target)
        arrive(target, via: via, counted: false)
    }

    private func arrive(_ target: WindowSpot, via: PanelVia?, counted: Bool = true) {
        if counted { moves += 1 }
        if let via { PanelUsage.shared.stamp(via) }
        column.overlayOpen = false
        spot = target
    }

    /// A window wide enough to dock the column holds no floating one.
    func bandsChanged(_ bands: WindowLayout.Bands) {
        if !bands.overlayColumn, column.overlayOpen { column.overlayOpen = false }
    }

    // MARK: - what is remembered

    func toggleColumn(overlay: Bool) {
        column.toggle(spot.place, overlay: overlay)
        if !overlay { PanelPlacement.saveChiefColumnState(column) }
    }

    /// A press that names what the slot holds: opened, never closed. A
    /// floating one leaves the remembered choice alone.
    func openColumn(overlay: Bool) {
        if !column.shown(spot.place, overlay: overlay) { toggleColumn(overlay: overlay) }
    }

    func toggleSidebar() {
        sidebarFolded.toggle()
        PanelPlacement.saveSidebarFolded(sidebarFolded)
    }

    func setSidebarWidth(_ width: CGFloat) {
        sidebarWidth = WindowLayout.clampSidebar(width)
        PanelPlacement.saveSidebarWidth(sidebarWidth)
    }
}
