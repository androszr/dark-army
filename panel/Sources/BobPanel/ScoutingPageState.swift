import Combine
import Foundation

/// The Scouting page's own view state: the list, the ticks, which verb is
/// armed, the add field and the daemon's last words. Held by `PanelView` in a
/// plain `@State` — which does not observe it — and observed by the pane
/// alone, so a reload redraws this page and not the window
/// (`AutopilotPageState`'s rule). Main actor only.
@MainActor
final class ScoutingPageState: ObservableObject {
    /// The two verbs that ask twice.
    enum Armed: Equatable { case create, delete }

    @Published var list = ScoutingList()
    @Published var selection: Set<String> = []
    @Published var armed: Armed?
    /// The scouted page whose whole-page Delete is armed (asks twice too).
    @Published var armedSource: String?
    /// A write is in flight: every button draws held.
    @Published var working = false
    /// The daemon's words after the last press, drawn under the add line.
    @Published var words = ""
    /// The add field.
    @Published var link = ""
    /// Links sent and not yet answered. An add never holds the add line: the
    /// field empties as a link is sent, so the next one can be pasted while
    /// the daemon is still making the first one's card.
    @Published var adding = 0
    /// Ideas whose steps are unfolded.
    @Published var expanded: Set<String> = []
    /// Scouted pages whose ideas are shown. Every page starts folded each
    /// time the page is entered and opens on a click on its heading.
    @Published var openSources: Set<String> = []
    /// Scout's newest day was unfolded once since the page was entered.
    var dayShown = false
    @Published var readAt: Date?
    @Published var loading = false
    /// The list has been read at least once, so "no pages" is an answer.
    @Published var listed = false

    /// Every open idea's key in the page's order.
    var order: [String] { list.openKeys }

    func apply(list fetched: ScoutingList) {
        list = fetched
        listed = true
        // A reload disarms, and a tick on an idea that is no longer open goes.
        selection = ScoutingRules.pruned(selection, open: Set(fetched.openKeys))
        armed = nil
        armedSource = nil
    }

    /// Unfold Scout's newest day once per visit.
    func showNewestDay() {
        guard !dayShown, let day = list.sources.first(where: { $0.id.hasSuffix("-scouting-daily") })
        else { return }
        dayShown = true
        openSources.insert(day.id)
    }

    func toggle(_ key: String) {
        selection = ScoutingRules.toggled(selection, key)
        armed = nil
    }

    func clearSelection() {
        selection = []
        armed = nil
    }

    func toggleExpanded(_ key: String) {
        expanded = ScoutingRules.toggled(expanded, key)
    }

    /// The keys a press sends, in the page's order.
    var joinedSelection: String {
        ScoutingRules.joined(selection, order: order)
    }
}
