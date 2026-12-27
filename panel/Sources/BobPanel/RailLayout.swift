import Foundation

/// The rules that decide what the workspace's two panes show and how a press
/// moves between them — written as plain functions so `RailLayoutTests` can
/// table them and the view cannot quietly drift.
///
/// Four decisions live here: whether the wide left pane is the board or the
/// selected agent's detail (`leftPane`); which rung Escape takes
/// (`escapeRung`); whether a click on a row selects or unselects it
/// (`selectionAfterTap`); whether a changed row list is allowed to re-aim the
/// selection (`reaimAfterListChange`). Two more are the arithmetic behind the
/// message/terminal divider in `AgentDetailPane` (`splitHeights`,
/// `draggedFraction`). Nothing here reads a window.
enum RailLayout {
    /// What the wide pane draws.
    enum LeftPane: Equatable {
        case board
        case detail(String)
        /// History, drawn across the board's pane. The board stays mounted
        /// underneath, the same way the agent's detail does.
        case history
        /// The Reports tab: the scout-report list, or one report opened,
        /// drawn across the board's pane. The board stays mounted
        /// underneath, History's way.
        case reports
        /// The Autopilot page: the goal list at its left edge and the chosen
        /// goal's page beside it, across the board's pane, Reports' way.
        case autopilot
        /// The Terminals view: every terminal Dark Army hosts, by project
        /// and then by session, drawn across the board's pane while the
        /// top bar's **terminals** chip is on. The rail keeps its tab.
        case terminals
        /// The Agents page: every session of the projects shown. An agent
        /// opened from it covers it (`detail`), and Back returns to it.
        case agents
        /// Testing Machines: the other Macs that run tests.
        case testMachines
    }

    /// History and Reports take the board's place whatever is selected. The detail
    /// takes it only on the Agents tab with a row selected. Every other tab
    /// shows the board alone. The Terminals view (`terminals`) covers the
    /// board on every tab that is not itself a wide page — Inbox and
    /// Agents — so those rails stay usable beside it; Comm lives inside it,
    /// as the Lead Agents group.
    static func leftPane(tab: PanelView.Tab, selected: String?,
                         terminals: Bool = false) -> LeftPane {
        if tab == .history { return .history }
        if tab == .reports { return .reports }
        if tab == .autopilot { return .autopilot }
        if terminals { return .terminals }
        if tab.showsFleet, let selected { return .detail(selected) }
        return .board
    }

    /// The page a place shows (`Tab.tucked`), or nil.
    static func page(for place: WindowPlace) -> PanelView.Tab? {
        switch place {
        case .library: return .reports
        case .autopilot: return .autopilot
        case .history: return .history
        default: return nil
        }
    }

    /// The pane the window's one spot draws (`WindowNav.spot`): what
    /// `PanelView`, `ChiefPlacement` and `PanelUsageRules` all read.
    static func pane(for spot: WindowSpot) -> LeftPane {
        if spot.place == .sessions, spot.agent == nil { return .agents }
        if spot.place == .testMachines, spot.agent == nil { return .testMachines }
        return leftPane(tab: page(for: spot.place) ?? .agents, selected: spot.agent,
                 terminals: spot.place.isTerminalPlace)
    }

    /// The board is what is drawn: no other place, no agent over it.
    static func boardOnShow(_ spot: WindowSpot) -> Bool {
        spot.place == .board && spot.agent == nil
    }

    /// Escape's ladder, innermost first. It never hides the window.
    enum EscapeRung: Equatable {
        /// Stop typing, or clear a live filter.
        case endEditing
        /// Close the list under the toolbar's coral label.
        case closeList
        /// Close the Chief Agent's column floating over a narrow window.
        case closeColumn
        /// Close the board's quick look.
        case closeLook
        /// Close the Ship panel beside the board.
        case closeShip
        /// Clear the board's search and filters.
        case clearSearch
        /// Let go of the chosen card and the picked ones.
        case clearChoice
        /// Close the open agent.
        case deselect
        /// Leave a project drill-in.
        case popDrill
        /// Go Back one step; the Board when there is nowhere to go back to.
        case back
    }

    static func escapeRung(editing: Bool, filterActive: Bool,
                           listOpen: Bool = false, columnOpen: Bool = false,
                           boardLook: Bool = false, boardShip: Bool = false,
                           boardSearching: Bool = false,
                           boardPicked: Bool = false,
                           detailOpen: Bool = false,
                           drilledIn: Bool = false) -> EscapeRung {
        if editing || filterActive { return .endEditing }
        if listOpen { return .closeList }
        if columnOpen { return .closeColumn }
        if boardLook { return .closeLook }
        if boardShip { return .closeShip }
        if boardSearching { return .clearSearch }
        if boardPicked { return .clearChoice }
        if detailOpen { return .deselect }
        if drilledIn { return .popDrill }
        return .back
    }

    /// A click on the selected row unselects it (the board comes back); a
    /// click anywhere else selects that row.
    static func selectionAfterTap(selected: String?, tapped: String) -> String? {
        tapped == selected ? nil : tapped
    }

    /// Only a *pruned* selection re-aims: a row that left the list takes the
    /// highlight with it and the top waiter is picked instead. An empty
    /// selection — the reader closed the detail on purpose — stays empty
    /// until they open the panel again or pick a row.
    static func reaimAfterListChange(selected: String?, listed: Set<String>) -> Bool {
        guard let selected else { return false }
        return !listed.contains(selected)
    }

    /// Whether the first snapshot after a deliberate open may aim the
    /// selection at whoever needs you. `hide()` stops the SSE client, so the
    /// open's own aim (`FocusRouter.shown`) runs against a frozen snapshot
    /// and a waiter that appeared while the panel was hidden is only listed
    /// by the attach frame ~100ms later — `pending` is the one-shot that
    /// carries the aim over to it. It fires only where that first aim found
    /// nothing (`selected` is nil: a selection already made — by the stale
    /// aim, a banner's focus request or a click — is left alone) and where no
    /// card reveal is holding the board (`revealedForCard`: the reverse jump
    /// and the `card ⌗` chip both ask for the *board*, and an aim would draw
    /// the top waiter's detail over the card they just revealed).
    static func aimAfterSnapshot(pending: Bool, selected: String?,
                                 revealedForCard: Bool) -> Bool {
        pending && selected == nil && !revealedForCard
    }

    /// Split `total` between the message region (top) and the terminal
    /// (bottom), the bottom taking `fraction`. Both halves are held at
    /// `minEach` where `total` allows; below `2 * minEach` the height is
    /// split evenly. Always sums to `total`.
    static func splitHeights(total: CGFloat, fraction: CGFloat,
                             minEach: CGFloat) -> (top: CGFloat, bottom: CGFloat) {
        let total = max(0, total)
        if total < 2 * minEach {
            let half = total / 2
            return (total - half, half)
        }
        let bottom = min(max(total * fraction, minEach), total - minEach)
        return (total - bottom, bottom)
    }

    /// The terminal's share after a drag of `delta` points (positive is
    /// downward, which shrinks the terminal) from the share the drag began
    /// on. Clamped to 0.2…0.8 so neither region can be dragged away; a
    /// `total` of zero or less leaves the share alone.
    static func draggedFraction(start: CGFloat, delta: CGFloat,
                                total: CGFloat) -> CGFloat {
        guard total > 0 else { return start }
        return min(0.8, max(0.2, start - delta / total))
    }

    /// The divider's share of the height, in `splitHeights`' terms, is what
    /// `draggedFraction` and `steppedFraction` both move.
    static let fractionStep: CGFloat = 0.1

    /// The terminal's share after one keyboard / assistive step: `up`
    /// grows the terminal by `fractionStep`, `down` shrinks it, under the
    /// same 0.2…0.8 clamp the drag has.
    static func steppedFraction(start: CGFloat, up: Bool) -> CGFloat {
        let next = up ? start + fractionStep : start - fractionStep
        return min(0.8, max(0.2, next))
    }
}
