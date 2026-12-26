import Combine
import Foundation

/// The Library's sources, in the order their column draws them.
enum LibrarySource: String, CaseIterable {
    case approve, plans, reports

    /// A missing or unknown saved value reads as Plans.
    static func named(_ raw: String?) -> LibrarySource {
        raw.flatMap(LibrarySource.init(rawValue:)) ?? .plans
    }

    var title: String {
        switch self {
        case .approve: return "Plans to approve"
        case .plans: return "Plans"
        case .reports: return "Scout reports"
        }
    }

    var symbol: String {
        switch self {
        case .approve: return "checkmark.seal"
        case .plans: return "doc.text"
        case .reports: return "binoculars"
        }
    }

    var showsPlans: Bool { self != .reports }
}

/// The toolbar's search field for a page that has its own.
final class PageSearch: ObservableObject {
    let prompt: String
    @Published var text = ""

    init(prompt: String) {
        self.prompt = prompt
    }
}

/// One plan's text as read once: the hash is of the **whole file**, the body
/// is that same text with its title line taken off for drawing.
struct PlanDocument: Equatable {
    var path = ""
    var digest = ""
    var title = ""
    var body = ""

    enum Outcome: Equatable {
        case read(PlanDocument)
        case refused(String)
    }

    /// Reads the file inside `root`, once. Missing and too large say so with
    /// the path; a truncated text is never hashed.
    static func load(path: String, root: String) -> Outcome {
        guard let file = BoardDocuments.resolve(path, root: root) else {
            return .refused("This plan is not there any more: \(path)")
        }
        let size = (try? FileManager.default.attributesOfItem(atPath: file)[.size] as? Int) ?? nil
        if let size, size > BoardDocuments.maxBytes {
            return .refused("This plan is too large to show here: \(path)")
        }
        guard let text = BoardDocuments.read(file) else {
            return .refused("This plan could not be read: \(path)")
        }
        return .read(make(path: path, text: text))
    }

    static func make(path: String, text: String) -> PlanDocument {
        var lines = text.components(separatedBy: "\n")
        var title = ""
        if let at = lines.firstIndex(where: { !$0.trimmingCharacters(in: .whitespaces).isEmpty }),
           lines[at].hasPrefix("# ") {
            title = String(lines[at].dropFirst(2)).trimmingCharacters(in: .whitespaces)
            lines.remove(at: at)
        }
        return PlanDocument(path: path, digest: BoardCardSheet.digest(text),
                            title: title, body: lines.joined(separator: "\n"))
    }
}

/// The plan lists as drawn: the waiting group on top, then one group for each
/// project. A waiting plan is never listed twice.
struct LibraryPlanList: Equatable {
    var waiting: [PlanRow] = []
    /// Every waiting plan, however many are drawn.
    var waitingTotal = 0
    var groups: [LibraryRules.Group] = []
    var totals: [String: Int] = [:]

    /// The rows in the order they are drawn: what ↑ and ↓ walk.
    var order: [PlanRow] { waiting + groups.flatMap(\.rows) }
    var isEmpty: Bool { waiting.isEmpty && groups.isEmpty }

    static func make(index: PlanIndex, board: Board, scope: Set<String>,
                     query: String, source: LibrarySource,
                     expanded: Set<String>) -> LibraryPlanList {
        func shown(_ row: PlanRow) -> Bool {
            (scope.isEmpty || scope.contains(row.project))
                && PlanSearch.matches(query: query, row: row)
        }
        // `truncated: true` always: a waiting card the list does not carry
        // (a project that is not enrolled, a shortened list) is still here.
        let all = LibraryRules.waitingRows(index.rows, board: board, truncated: true)
        var out = LibraryPlanList()
        let waiting = all.filter(shown)
        out.waitingTotal = waiting.count
        if source == .approve {
            out.waiting = waiting
            return out
        }
        out.waiting = Array(waiting.prefix(LibraryRules.waitingShown))
        let chosen = scope.count == 1 ? scope.first ?? "" : ""
        out.groups = LibraryRules.groups(index.rows.filter(shown), excluding: all,
                                         chosen: chosen).map { group in
            out.totals[group.project] = group.rows.count
            if expanded.contains(group.project) { return group }
            return LibraryRules.Group(project: group.project,
                                      rows: Array(group.rows.prefix(LibraryRules.groupShown)))
        }
        return out
    }
}

/// The Library's own view state: the source, what is chosen in each list, the
/// search and each read's `Fetched`. Held by `PanelView` unobserved and
/// observed by the page and the toolbar's line alone. Choice is by path, so a
/// refresh or a new order keeps it.
@MainActor
final class LibraryState: ObservableObject {
    static let follows = "That plan no longer waits for you. Nothing was sent."
    static let changed = "That card now has another plan. Nothing was sent."

    @Published private(set) var source: LibrarySource
    let search = PageSearch(prompt: "Search the library")
    /// The reports' list, search hits and folds.
    let reports = ReportsPageState()

    @Published var plans = Fetched<PlanIndex>()
    @Published var reportList = Fetched<ScoutReportIndex>()
    @Published var reading: Set<LibrarySource> = []
    /// The chosen plan's row is kept whole: the reader keeps it when the list
    /// changes under it.
    @Published private(set) var chosenPlan: PlanRow?
    @Published var chosenReport = ""
    @Published var planDocument = Fetched<PlanDocument>()
    @Published var report = Fetched<ScoutReportBody>()
    @Published var hitsDetail = ""
    @Published var expanded: Set<String> = []
    /// The sources stand in the toolbar's menu (under 900 points of content).
    @Published var sourcesInMenu = false
    /// Words under a press that was not taken, by press id.
    @Published var refusals: [String: String] = [:]
    /// Approvals the daemon said yes to: `<card id>\u{1}<digest>`.
    @Published private(set) var approved: Set<String> = []
    /// Follow-ups the daemon said it filed: `<report path>\u{1}<line>`.
    @Published private(set) var filed: Set<String> = []
    /// Presses on the wire, by press id.
    @Published private(set) var sending: Set<String> = []
    /// Steps on Refresh and after the page's own presses.
    @Published var reload = 0
    /// Steps when Space asks the reader to scroll.
    @Published var scrollRequest = 0

    private var tokens: [String: String] = [:]
    let presses: LookPresses
    private var watching: AnyCancellable?

    init(source: LibrarySource? = nil, presses: LookPresses? = nil) {
        self.source = source ?? LibrarySource.named(PanelPlacement.librarySource())
        self.presses = presses ?? LookPresses.shared
        // The toolbar draws the field: a change redraws whoever watches this
        // state, the list's filter and the empty page included.
        watching = search.$text.removeDuplicates().dropFirst().sink { [weak self] text in
            guard let self else { return }
            self.objectWillChange.send()
            self.reports.search = text
        }
        PanelUsage.shared.librarySource(plans: self.source.showsPlans)
    }

    var query: String { search.text }

    func show(_ next: LibrarySource) {
        guard next != source else { return }
        source = next
        PanelPlacement.saveLibrarySource(next.rawValue)
        PanelUsage.shared.librarySource(plans: next.showsPlans)
    }

    func refresh() { reload += 1 }

    /// The sidebar's choice moved: a chosen item of another project is let go.
    func narrow(to scope: Set<String>) {
        guard !scope.isEmpty else { return }
        if let row = chosenPlan, !scope.contains(row.project) {
            chosenPlan = nil
            planDocument.reset()
        }
        if let row = reports.index.rows.first(where: { $0.path == chosenReport }),
           !scope.contains(row.project) {
            choose(report: "")
        }
    }

    // MARK: choosing

    func choose(plan row: PlanRow) {
        let another = chosenPlan?.path != row.path
        if chosenPlan != row { chosenPlan = row }
        if another { planDocument.reset() }
    }

    /// A list or the board names the chosen plan again: keep its row current
    /// (a plan chosen before its card existed gains it). A plan two cards
    /// share keeps the card it was opened for, unless that card is gone or
    /// the other one is the one that waits.
    func keep(_ listed: PlanRow, board: Board) {
        guard let held = chosenPlan, held.path == listed.path, held != listed else { return }
        var next = listed
        if !held.cardId.isEmpty, listed.cardId != held.cardId,
           board.cards.contains(where: { $0.id == held.cardId }),
           !board.cards.contains(where: { $0.id == listed.cardId && LibraryRules.waits($0) }) {
            next.cardId = held.cardId
            next.cardTitle = held.cardTitle
            next.cardColumn = held.cardColumn
        }
        if next != held { chosenPlan = next }
    }

    /// The first item of the list on show stands chosen when nothing is.
    func chooseFirst(plan: PlanRow?, report path: String?) {
        if chosenPlan == nil, let plan { choose(plan: plan) }
        if chosenReport.isEmpty, let path { choose(report: path) }
    }

    func choose(report path: String) {
        guard chosenReport != path else { return }
        chosenReport = path
        report.reset()
    }

    /// ↑ / ↓ in the list on show. The first press from nothing lands on the
    /// first row going down and the last going up.
    func walk(step: Int, plans order: [PlanRow], reports paths: [String]) {
        if source.showsPlans {
            let at = order.firstIndex { $0.path == chosenPlan?.path }
            if let next = ScoutReportListNav.next(index: at, count: order.count, step: step) {
                choose(plan: order[next])
            }
        } else {
            let at = paths.firstIndex(of: chosenReport)
            if let next = ScoutReportListNav.next(index: at, count: paths.count, step: step) {
                choose(report: paths[next])
            }
        }
    }

    // MARK: freshness

    /// The toolbar's line for the source on show.
    var freshness: (readAt: Date?, loading: Bool, failed: Bool) {
        func parts<V: Equatable>(_ fetched: Fetched<V>) -> (Date?, Bool) {
            var failed = false
            if case .failed = fetched.state { failed = true }
            if case .shown(_, let old) = fetched.state, old != nil { failed = true }
            return (fetched.readAt == .distantPast ? nil : fetched.readAt, failed)
        }
        let (readAt, failed) = source.showsPlans ? parts(plans) : parts(reportList)
        return (readAt, reading.contains(source.showsPlans ? .plans : .reports), failed)
    }

    // MARK: reads

    func loadPlans(_ fetch: () async -> PlanIndex?) async {
        plans.retrying()
        reading.insert(.plans)
        let reply = await fetch()
        guard !Task.isCancelled else { return }
        reading.remove(.plans)
        // A list the daemon could not make keeps what was on screen.
        let good = reply?.available == true ? reply : nil
        plans.take(good, reason: reply == nil ? "" : PlanIndex.unavailableLine,
                   isEmpty: { $0.rows.isEmpty })
    }

    func loadReports(_ fetch: () async -> ScoutReportIndex?) async {
        reportList.retrying()
        reading.insert(.reports)
        let reply = await fetch()
        guard !Task.isCancelled else { return }
        reading.remove(.reports)
        let good = reply?.available == true ? reply : nil
        reportList.take(good, reason: reply == nil ? "" : ScoutReportIndex.unavailableLine,
                        isEmpty: { $0.rows.isEmpty })
        if let good, reports.index != good { reports.index = good }
    }

    /// The reports' text search: nothing below the threshold, else a 300 ms
    /// pause, then one read. A reply for a needle typed past is dropped.
    func loadHits(_ fetch: (String) async -> ScoutReportIndex?) async {
        let key = bodyKey
        reports.searching = false
        guard !key.isEmpty else {
            reports.hits = ScoutReportIndex()
            hitsDetail = ""
            return
        }
        try? await Task.sleep(nanoseconds: 300_000_000)
        guard !Task.isCancelled else { return }
        reports.searching = true
        let reply = await fetch(key)
        guard !Task.isCancelled else { return }
        reports.searching = false
        guard let outcome = ReportsLoad.applyHits(requested: key, current: bodyKey,
                                                  fetched: reply)
        else { return }
        reports.hits = outcome.value
        hitsDetail = outcome.detail
    }

    var bodyKey: String {
        ScoutReportSearch.wantsBodySearch(query) ? ScoutReportSearch.bodyNeedle(query) : ""
    }

    /// The chosen report's text. A pause first, so a held arrow does not
    /// fetch every report on the way; a late reply is dropped.
    func loadReport(_ fetch: (String) async -> ScoutReportBody?) async {
        let path = chosenReport
        guard !path.isEmpty else { return }
        try? await Task.sleep(nanoseconds: 150_000_000)
        guard !Task.isCancelled, chosenReport == path else { return }
        report.retrying()
        let reply = await fetch(path)
        guard !Task.isCancelled, chosenReport == path else { return }
        let good = reply?.available == true ? reply : nil
        report.take(good, reason: reply?.reason ?? "", isEmpty: { _ in false })
    }

    /// The chosen plan's file, read and hashed off the main thread on each
    /// choice, Refresh and Try again. The text on screen stays until the new
    /// one arrives, and its hash is the one of that read.
    func loadPlanDocument() async {
        guard let row = chosenPlan else { return }
        try? await Task.sleep(nanoseconds: 150_000_000)
        guard !Task.isCancelled, chosenPlan?.path == row.path else { return }
        planDocument.retrying()
        let path = row.path
        let root = row.root
        let outcome = await Task.detached { PlanDocument.load(path: path, root: root) }.value
        guard !Task.isCancelled, chosenPlan?.path == path else { return }
        switch outcome {
        case .read(let document):
            planDocument.take(document, isEmpty: { _ in false })
        case .refused(let words):
            planDocument.take(nil, reason: words, isEmpty: { _ in false })
        }
    }

    // MARK: approval

    static func approveID(_ cardId: String) -> String { "card:\(cardId):approve" }

    func isApproved(_ card: BoardCard, digest: String) -> Bool {
        !digest.isEmpty && (card.planApproved == digest
            || approved.contains("\(card.id)\u{1}\(digest)"))
    }

    /// Holds the approval for five seconds with Undo. The closure carries the
    /// card's id, the path, the hash and the way to send, never a view; at
    /// the send the card is looked up again and sent only if it still waits.
    func approve(card: BoardCard, digest: String,
                 board: @escaping @MainActor () -> Board,
                 send: @escaping @MainActor (String, String, String) async -> ActionResult) {
        let cardId = card.id
        let planPath = card.planPath
        let id = Self.approveID(cardId)
        refusals[id] = nil
        presses.press(id: id, words: "Approving “\(card.title)”", counts: .other) { [weak self] in
            guard let live = board().cards.first(where: { $0.id == cardId }),
                  LibraryRules.waits(live) else {
                self?.refusals[id] = Self.follows
                return
            }
            guard live.planPath == planPath else {
                self?.refusals[id] = Self.changed
                return
            }
            PanelUsage.shared.cardVerb(.approve, via: .library, column: live.column,
                                       source: live.source)
            self?.sending.insert(id)
            LastSends.run {
                let result = await send(cardId, planPath, digest)
                guard let self else { return }
                self.sending.remove(id)
                if result.ok {
                    self.approved.insert("\(cardId)\u{1}\(digest)")
                    self.refresh()
                } else {
                    self.refusals[id] = result.detail
                    // The plan may have been rewritten: read it again.
                    self.refresh()
                }
            }
        }
    }

    // MARK: follow-ups

    static func followKey(_ path: String, _ line: String) -> String { "\(path)\u{1}\(line)" }

    private func token(_ key: String) -> String {
        if let held = tokens[key] { return held }
        let made = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        tokens[key] = made
        return made
    }

    func followPressID(_ path: String, _ line: String) -> String {
        "report:\(path):\(token(Self.followKey(path, line)))"
    }

    static func followAllID(_ path: String) -> String { "report:\(path):all" }

    /// The follow-ups of a report not filed yet.
    func unfiled(_ body: ScoutReportBody) -> [String] {
        (body.header["follow_ups"]?.lines ?? [])
            .filter { !filed.contains(Self.followKey(body.path, $0)) }
    }

    typealias CreateCard = @MainActor (_ title: String, _ notes: String, _ project: String,
                                       _ root: String, _ token: String) async -> ActionResult

    /// Files follow-up lines as Prep cards, held for five seconds with Undo.
    /// One press for one line, or one for all of them (only one Undo can be
    /// seen).
    func file(_ lines: [String], body: ScoutReportBody, row: ScoutReportRow?,
              create: @escaping CreateCard) {
        guard let first = lines.first else { return }
        let path = body.path
        let id = lines.count == 1 ? followPressID(path, first) : Self.followAllID(path)
        guard !sending.contains(id) else { return }
        let project = body.project.isEmpty ? (row?.project ?? "") : body.project
        let root = body.root.isEmpty ? (row?.root ?? "") : body.root
        let items = lines.map { line in
            (key: Self.followKey(path, line), title: ScoutFollowUp.title(line),
             notes: ScoutFollowUp.notes(line: line, path: path),
             token: token(Self.followKey(path, line)))
        }
        for item in items { refusals[item.key] = nil }
        let words = items.count == 1 ? "Filing “\(items[0].title)”"
            : "Filing \(items.count) follow-ups"
        presses.press(id: id, words: words, counts: .followUp) { [weak self] in
            self?.sending.insert(id)
            LastSends.run {
                var made = false
                for item in items {
                    if let self, self.filed.contains(item.key) { continue }
                    let result = await create(item.title, item.notes, project, root, item.token)
                    if result.ok {
                        made = true
                        self?.filed.insert(item.key)
                    } else {
                        self?.refusals[item.key] = result.detail
                    }
                }
                self?.sending.remove(id)
                if made { self?.refresh() }
            }
        }
    }
}
