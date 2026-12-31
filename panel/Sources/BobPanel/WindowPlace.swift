import Foundation

// Where the window is, and how big its parts are
// (`docs/panel-window-contract.md`, *The window's frame*). Foundation only:
// no view, no client, no clock of its own.

/// The window's places: the eight views, then the five agent places.
enum WindowPlace: String, CaseIterable, Equatable, Hashable {
    case dashboard, board, terminals, library, autopilot, history
    /// The Agents page (`AgentsPage`): every session of the projects shown.
    case sessions
    /// The other Macs that run tests (`TestMachinesPage`).
    case testMachines = "test_machines"
    case chief, delivery, leads, support, scout
    /// Where the day's money went (`CostsPage`), opened from Spend today.
    case costs

    /// The places the View menu and ⌘1 to ⌘8 name, in the keys' order. A
    /// new page comes last, so the others keep the keys they had.
    static let views: [WindowPlace] = [.dashboard, .board, .terminals, .library,
                                       .autopilot, .history, .sessions, .testMachines]
    /// The views above the projects in the sidebar, in its order.
    static let sidebarTop: [WindowPlace] = [.dashboard, .board, .sessions, .terminals, .library]
    /// The five conversations under the projects.
    static let agents: [WindowPlace] = [.chief, .delivery, .leads, .support, .scout]

    /// ⌘1 to ⌘8, nil for the agent places.
    var number: Int? {
        Self.views.firstIndex(of: self).map { $0 + 1 }
    }

    var title: String {
        switch self {
        case .dashboard: return "Dashboard"
        case .board: return "Board"
        case .terminals: return "Terminals"
        case .library: return "Library"
        case .autopilot: return "Autopilot"
        case .history: return "History"
        case .sessions: return "Agents"
        case .testMachines: return "Testing Machines"
        case .costs: return "Costs"
        case .chief: return "Chief Agent"
        case .delivery: return "Delivery Agent"
        case .leads: return "Lead Agents"
        case .support: return "Support Agents"
        case .scout: return "Scout Agent"
        }
    }

    var symbol: String {
        switch self {
        case .dashboard: return "square.grid.2x2"
        case .board: return "rectangle.split.3x1"
        case .terminals: return "terminal"
        case .library: return "books.vertical"
        case .autopilot: return "airplane"
        case .history: return "clock.arrow.circlepath"
        case .sessions: return "person.2"
        case .testMachines: return "desktopcomputer"
        case .costs: return "dollarsign.circle"
        case .chief: return "briefcase"
        case .delivery: return "gauge.with.needle"
        case .leads: return "antenna.radiowaves.left.and.right"
        case .support: return "lifepreserver"
        case .scout: return "binoculars"
        }
    }

    /// The places drawn by the Terminals view, where an agent in the spot is
    /// the terminal aimed at rather than a detail over the page.
    var isTerminalPlace: Bool {
        switch self {
        case .terminals, .chief, .delivery, .leads, .support, .scout: return true
        default: return false
        }
    }
}

/// One place, with an agent opened on it or not.
struct WindowSpot: Equatable, Hashable {
    var place: WindowPlace
    var agent: String?

    init(_ place: WindowPlace, agent: String? = nil) {
        self.place = place
        self.agent = agent
    }
}

/// Back and forward. Never two equal neighbours; a spot naming an agent the
/// snapshot no longer lists, or an agent's place whose conversation has
/// closed, is skipped and dropped.
struct WindowTrail: Equatable {
    static let cap = 50
    private(set) var backStack: [WindowSpot] = []
    private(set) var forwardStack: [WindowSpot] = []

    /// A new visit: `from` goes on the back stack and the forward stack is
    /// forgotten. Going where you are is nothing.
    mutating func visit(from: WindowSpot, to: WindowSpot) {
        guard from != to else { return }
        push(from, onto: &backStack)
        forwardStack = []
    }

    /// An opened agent was closed: its spot leaves both stacks, no two equal
    /// neighbours stay, and Back does not point at what is already shown.
    mutating func close(_ closed: WindowSpot, showing: WindowSpot) {
        func tidy(_ stack: [WindowSpot]) -> [WindowSpot] {
            var out: [WindowSpot] = []
            for spot in stack where spot != closed && spot != out.last { out.append(spot) }
            if out.last == showing { out.removeLast() }
            return out
        }
        backStack = tidy(backStack)
        forwardStack = tidy(forwardStack)
    }

    mutating func back(from current: WindowSpot,
                       live: (String) -> Bool,
                       open: (WindowPlace) -> Bool = { _ in true }) -> WindowSpot? {
        guard let spot = Self.pop(&backStack, current: current, live: live, open: open)
        else { return nil }
        push(current, onto: &forwardStack)
        return spot
    }

    mutating func forward(from current: WindowSpot,
                          live: (String) -> Bool,
                          open: (WindowPlace) -> Bool = { _ in true }) -> WindowSpot? {
        guard let spot = Self.pop(&forwardStack, current: current, live: live, open: open)
        else { return nil }
        push(current, onto: &backStack)
        return spot
    }

    private static func pop(_ stack: inout [WindowSpot], current: WindowSpot,
                            live: (String) -> Bool,
                            open: (WindowPlace) -> Bool) -> WindowSpot? {
        while let spot = stack.popLast() {
            if spot == current { continue }
            if let agent = spot.agent, !live(agent) { continue }
            if !open(spot.place) { continue }
            return spot
        }
        return nil
    }

    private func push(_ spot: WindowSpot, onto stack: inout [WindowSpot]) {
        if stack.last == spot { return }
        stack.append(spot)
        if stack.count > Self.cap { stack.removeFirst(stack.count - Self.cap) }
    }
}

/// Where the window opens. At launch the Dashboard; later the Dashboard when
/// something waits, else the last spot.
enum WindowOpening {
    static func place(atLaunch: Bool, needs: Int, last: WindowSpot) -> WindowSpot {
        if atLaunch || needs > 0 { return WindowSpot(.dashboard) }
        return last
    }
}

/// Every width and limit of the frame, in logical points (the panel's own,
/// before its text size).
enum WindowLayout {
    static let minWidth: CGFloat = 960
    static let minHeight: CGFloat = 600

    static let sidebar: CGFloat = 236
    static let sidebarMin: CGFloat = 200
    static let sidebarMax: CGFloat = 320
    static let inset: CGFloat = 8

    static let column: CGFloat = 340
    static let columnMin: CGFloat = 300
    static let columnMax: CGFloat = 560

    /// Below this the Chief column is an overlay.
    static let overlayBelow: CGFloat = 1_100
    /// Below this the sidebar folds to icons.
    static let foldBelow: CGFloat = 1_000
    /// Below this *toolbar* width search is an icon, one ring stays, More goes.
    static let compactToolbarBelow: CGFloat = 760
    /// Below this toolbar width a bar with a shrinking menu drops its segments.
    static let menuBarSegmentsFrom: CGFloat = 900

    /// The narrowest the board and an agent stand side by side.
    static let boardBeside: CGFloat = 420
    static let agentBeside: CGFloat = 480

    /// The least the toolbar keeps beside a docked Chief column.
    static let toolbarFloor: CGFloat = 508
    /// The narrowest a docked column is squeezed to keep that floor.
    static let columnSqueezed: CGFloat = 260

    /// The docked column's drawn width: as dragged, less where the sidebar
    /// and the toolbar's floor leave it no room.
    static func dockedColumn(dragged: CGFloat, window: CGFloat,
                             sidebar: CGFloat) -> CGFloat {
        let room = window - sidebar - inset - 1 - toolbarFloor
        return Swift.min(dragged, Swift.max(room, columnSqueezed))
    }

    /// The window's width where it still decides the column's; past this
    /// every column fits, and a resize redraws nothing.
    static var widestSqueeze: CGFloat {
        sidebarMax + inset + 1 + toolbarFloor + columnMax
    }

    /// The crossed limits, as one value to watch: a resize redraws the frame
    /// only when one of these changes.
    struct Bands: Equatable {
        var overlayColumn: Bool
        var foldSidebar: Bool
    }

    static func bands(width: CGFloat) -> Bands {
        Bands(overlayColumn: width < overlayBelow, foldSidebar: width < foldBelow)
    }

    static func clampSidebar(_ width: CGFloat) -> CGFloat {
        guard width.isFinite else { return sidebar }
        return Swift.min(Swift.max(width, sidebarMin), sidebarMax)
    }

    /// The folded sidebar clears the window's three buttons, whose right edge
    /// is measured in the window's own points and divided by the text size.
    static func foldedSidebar(trafficLightsRight: CGFloat, scale: CGFloat) -> CGFloat {
        let s = scale > 0 ? scale : 1
        return ((trafficLightsRight + inset) / s).rounded(.up)
    }

    enum AgentPlacement: Equatable { case beside, over }

    /// An open agent stands beside the Board when both fit, and covers the
    /// content everywhere else.
    static func agentPlacement(place: WindowPlace, content: CGFloat) -> AgentPlacement {
        guard place == .board, content >= boardBeside + 1 + agentBeside else { return .over }
        return .beside
    }

    /// The agent's width beside the board, keeping both at their floors.
    static func agentWidth(dragged: CGFloat, content: CGFloat) -> CGFloat {
        let most = content - boardBeside - 1
        return Swift.min(Swift.max(dragged, agentBeside), Swift.max(most, agentBeside))
    }
}
