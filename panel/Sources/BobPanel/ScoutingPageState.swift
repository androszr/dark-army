import Combine
import Foundation

/// The Scouting page's own view state: the list, the ticks, the add field and
/// what became of the last press. Held by `PanelView` in a plain `@State` —
/// which does not observe it — and observed by the pane and the toolbar's
/// line alone, so a reload redraws this page and not the window. Main actor
/// only.
@MainActor
final class ScoutingPageState: ObservableObject {
    /// What the bar says once a press was answered.
    enum Outcome: Equatable {
        case sending(Int)
        /// `note`: the daemon's words where planning did not start.
        case onBoard(Int, note: String)
        case notConfirmed
        case deleted(Int)
        case refused(String)
    }

    /// The reads after Create before the page says it is not confirmed.
    static let confirmReads = 6

    @Published var list = ScoutingList()
    @Published private(set) var fetched = Fetched<ScoutingList>()
    @Published var selection: Set<String> = []
    /// A write is in flight: every button draws held.
    @Published var working = false
    /// The daemon's words after the last add, drawn under the add line.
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
    /// The Scout Agent's newest day was unfolded once since the page was entered.
    var dayShown = false
    @Published var readAt: Date?
    @Published var loading = false
    /// The list has been read at least once, so "no pages" is an answer.
    @Published var listed = false
    /// The one question before a delete, drawn beside what it is about.
    @Published var ask: LookAsk?
    @Published private(set) var outcome: Outcome?
    /// The pressed ideas the next reads must call planned.
    @Published private(set) var confirming: [String] = []
    /// Steps on Refresh and after the page's own presses.
    @Published private(set) var reload = 0

    let search = PageSearch(prompt: "Search ideas")
    let presses: LookPresses
    private var note = ""
    private var reads = 0
    private var unconfirmed: [String] = []
    private var watching: AnyCancellable?

    init(presses: LookPresses? = nil) {
        self.presses = presses ?? .shared
        // The toolbar draws the field; the list narrows with it.
        watching = search.$text.removeDuplicates().dropFirst().sink { [weak self] _ in
            self?.objectWillChange.send()
        }
    }

    /// Every open idea's key in the page's order.
    var order: [String] { list.openKeys }

    func refresh() { reload += 1 }

    // MARK: reading

    static func isEmpty(_ list: ScoutingList) -> Bool {
        list.sources.isEmpty && list.pending.isEmpty
    }

    /// One read's answer; a list the daemon could not make keeps what is here.
    func take(_ reply: ScoutingList?) {
        let good = reply?.available == true ? reply : nil
        fetched.take(good, reason: reply?.detail ?? "", isEmpty: Self.isEmpty)
        if let good {
            readAt = Date()
            apply(list: good)
            showNewestDay()
        }
        confirm()
    }

    /// *Try again*: the page reads as loading at once.
    func retry() {
        fetched.retrying()
        refresh()
    }

    func apply(list fetched: ScoutingList) {
        list = fetched
        listed = true
        // A tick on an idea that is no longer open goes.
        selection = ScoutingRules.pruned(selection, open: Set(fetched.openKeys))
    }

    /// The toolbar's line.
    var freshness: (readAt: Date?, loading: Bool, failed: Bool) {
        var failed = false
        if case .failed = fetched.state { failed = true }
        if case .shown(_, let old) = fetched.state, old != nil { failed = true }
        return (readAt, loading, failed)
    }

    /// Unfold the Scout Agent's newest day once per visit.
    func showNewestDay() {
        guard !dayShown, let day = list.sources.first(where: { $0.id.hasSuffix("-scouting-daily") })
        else { return }
        dayShown = true
        openSources.insert(day.id)
    }

    // MARK: ticking

    func toggle(_ key: String) {
        selection = ScoutingRules.toggled(selection, key)
        settleOutcome()
    }

    func clearSelection() {
        selection = []
        settleOutcome()
    }

    /// Put away what the last press answered; a press still being confirmed
    /// goes on in the background.
    func settleOutcome() {
        if case .sending = outcome { return }
        outcome = nil
    }

    func toggleExpanded(_ key: String) {
        expanded = ScoutingRules.toggled(expanded, key)
    }

    /// The keys a press sends, in the page's order.
    var joinedSelection: String {
        ScoutingRules.joined(selection, order: order)
    }

    /// Escape after the field and the search: the ticks. False goes Back.
    func escape() -> Bool {
        guard !selection.isEmpty else { return false }
        clearSelection()
        return true
    }

    // MARK: the add line

    /// ⌘V anywhere on the page. True when the field took it.
    func paste(_ clipboard: String?, caretElsewhere: Bool) -> Bool {
        guard let url = ScoutingWords.pasted(clipboard, caretElsewhere: caretElsewhere)
        else { return false }
        link = url
        return true
    }

    // MARK: planning

    typealias Send = @MainActor (_ keys: String) async -> ScoutingReply

    /// Names the ideas as well as the verb: another choice is another press.
    static func planID(_ keys: [String]) -> String {
        "scouting:plan:" + keys.sorted().joined(separator: ",")
    }

    /// This page's own Create is waiting out its Undo.
    var holdsPlan: Bool { presses.current?.id.hasPrefix("scouting:plan:") == true }

    /// Holds Create plans for five seconds with Undo. At the send only the
    /// ideas still open on the page go.
    func plan(_ keys: [String], send: @escaping Send) {
        guard !keys.isEmpty, keys.count <= ScoutingRules.maxPlan, !working else { return }
        settleOutcome()
        presses.press(id: Self.planID(keys), words: ScoutingWords.creating(keys.count),
                      counts: .planIdeas) { [weak self] in
            var live = keys
            if let self {
                let open = Set(self.order)
                live = keys.filter(open.contains)
                guard !live.isEmpty else {
                    self.outcome = .refused(ScoutingWords.gone)
                    return
                }
                self.working = true
                self.outcome = .sending(live.count)
            }
            LastSends.run {
                let reply = await send(live.joined(separator: ","))
                self?.planned(live, reply: reply)
            }
        }
    }

    private func planned(_ keys: [String], reply: ScoutingReply) {
        working = false
        guard reply.ok else {
            // The ticks stay for another try.
            outcome = .refused(FetchedRule.reason(reply.detail))
            refresh()
            return
        }
        selection.subtract(keys)
        note = reply.refineOk ? "" : reply.detail
        reads = 0
        confirming = keys
        refresh()
    }

    /// The count on screen is the list's, never the press's.
    private func confirm() {
        guard !confirming.isEmpty else { return }
        reads += 1
        let seen = ScoutingWords.planned(confirming, open: list.openKeys)
        guard seen == confirming.count || reads >= Self.confirmReads else { return }
        unconfirmed = confirming
        confirming = []
        outcome = seen > 0 ? .onBoard(seen, note: note) : .notConfirmed
    }

    /// *Try again* under "Not confirmed yet": read, never sent twice.
    func readAgain() {
        reads = 0
        confirming = unconfirmed
        outcome = .sending(confirming.count)
        refresh()
    }

    // MARK: deleting

    static let deleteID = "scouting:delete"

    /// Asks once; the daemon re-checks every key.
    func askDelete(_ keys: [String], id: String, title: String? = nil,
                   send: @escaping Send) {
        guard !keys.isEmpty, !working else { return }
        ask = LookAsk(id: id, title: title ?? ScoutingWords.deleteTitle(keys.count),
                      detail: ScoutingWords.deleteDetail, act: "Delete",
                      keep: LookWords.keepThem) { [weak self] in
            self?.delete(keys, send: send)
        }
    }

    private func delete(_ keys: [String], send: @escaping Send) {
        guard !working else { return }
        working = true
        settleOutcome()
        LastSends.run { [weak self] in
            let reply = await send(keys.joined(separator: ","))
            guard let self else { return }
            self.working = false
            if reply.ok {
                self.selection.subtract(keys)
                self.outcome = .deleted(reply.deleted)
            } else {
                self.outcome = .refused(FetchedRule.reason(reply.detail))
            }
            self.refresh()
        }
    }
}
