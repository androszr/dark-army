import Foundation

/// The top bar's rules, Foundation-only so a test can pin them: which view the
/// bar says is showing, the words of the status tally, and when the rebuild
/// button earns its place. `BrandBar` draws these and decides none of them.
enum BrandBarRules {
    /// The view switch's segments (Q7): 26pt tall, words at 12pt — a target
    /// the size of the bar's other presses, inside `PanelMetrics.brandBar`.
    static let segmentHeight: CGFloat = 26
    static let segmentType: CGFloat = 12

    /// The views the bar's switch offers, in drawing order. The board is the
    /// first and the home: every other view covers it, and pressing it takes
    /// whatever covers it away.
    enum View: Equatable {
        case dashboard
        case board
        case terminals
        case page(String)

        /// The shell path the prompt shows, so the prompt never names a view
        /// that is not on screen.
        var path: String {
            switch self {
            case .dashboard: return "~/dashboard"
            case .board: return "~/board"
            case .terminals: return "~/terminals"
            case .page(let name): return "~/" + name.lowercased()
            }
        }
    }

    /// What covers the board now. The dashboard covers everything, the
    /// rail too, so it wins first. Terminals cover a page (opening them sends
    /// a wide page away), so they win; a page counts only when it is one of
    /// the bar's own pages.
    static func shown(terminals: Bool, page: String?, pages: [String],
                      dashboard: Bool = false) -> View {
        if dashboard { return .dashboard }
        if terminals { return .terminals }
        if let page, pages.contains(page) { return .page(page) }
        return .board
    }

    /// One piece of the status tally and whether it is the alarm.
    struct Part: Equatable {
        let text: String
        let alarm: Bool
    }

    /// The tally in place of a tagline: `offline` when the daemon is gone;
    /// otherwise working, need you and idle, each said only when it is not
    /// zero, and `quiet` when all three are. Need you is the held attention
    /// count (the same figure the red rule uses), never the raw bucket.
    static func status(connected: Bool, working: Int, attention: Int, idle: Int) -> [Part] {
        guard connected else { return [Part(text: "offline", alarm: true)] }
        var parts: [Part] = []
        if working > 0 { parts.append(Part(text: "\(working) working", alarm: false)) }
        if attention > 0 { parts.append(Part(text: "\(attention) need you", alarm: true)) }
        if idle > 0 { parts.append(Part(text: "\(idle) idle", alarm: false)) }
        return parts.isEmpty ? [Part(text: "quiet", alarm: false)] : parts
    }

    /// The rebuild button sits on the bar only when there is something to do
    /// or to say: the running build is older than the source, a rebuild is
    /// running, or the last one failed. A current build draws nothing — the
    /// settings menu keeps the same verb for a rebuild nobody needs.
    static func rebuildOnBar(canRebuild: Bool, stale: Bool, rebuilding: Bool,
                             outcome: String) -> Bool {
        canRebuild && (stale || rebuilding || outcome == "failed")
    }

    /// Room kept at the bar's leading edge for the window's own close,
    /// minimise and zoom buttons, which sit over it in the title row. In
    /// physical points; the bar divides by the panel's scale so the gap stays
    /// the same on screen at every size.
    static let trafficLightsInset: CGFloat = 78

    /// The ‹ back arrow at the bar's leading edge, after the traffic lights
    /// and before the mask: drawn only while a view reached by a press on
    /// the dashboard is up (`cameFromDashboard`, `PanelView.backToDashboard`)
    /// and the dashboard itself is not — one place, whatever the press led to.
    static func showsBackToDashboard(cameFromDashboard: Bool, dashboardShown: Bool) -> Bool {
        cameFromDashboard && !dashboardShown
    }

    /// Whether the way back survives the wide pane changing. The board
    /// coming back by its own route (a row's second click, Escape) ends it;
    /// the pane a dashboard press itself landed on (`landing`) does not —
    /// that change is the press, not the person moving on.
    static func keepsBackToDashboard(paneIsBoard: Bool, isLandingPane: Bool) -> Bool {
        isLandingPane || !paneIsBoard
    }

    /// The arrow's words, for its tooltip and VoiceOver.
    static let backToDashboardLabel = "Back to dashboard"

    /// What the top bar's waiting tally opens when pressed: the ranked
    /// inbox's top entry (`Inbox.items` is already in rank order), nil when
    /// nothing waits — and then the tally is plain text, no button.
    static func tallyTarget(_ ranked: [InboxItem]) -> InboxItem? { ranked.first }

    /// The tally's spoken hint.
    static let tallyHint = "Opens what is waiting on you first"
}
