import AppKit
import Combine
import SwiftUI

extension Foundation.Notification.Name {
    /// The footer's **Open Board** row. Posted on the local `NotificationCenter`
    /// like `.panelDidJump`, and for the same reason: the board window lives
    /// in *this* process, so the menu bar has nothing to do with it and no
    /// way to open it. A view has no handle on `AppDelegate` either.
    static let panelOpenBoard = Foundation.Notification.Name("bob.panelOpenBoard")
    /// The talk bubble's **Open Comm**: show the window on Lead Agents'
    /// chat. Opens, never toggles (`.panelOpenBoard`'s sibling).
    static let panelOpenComm = Foundation.Notification.Name("bob.panelOpenComm")
    /// The ⋯ button asking for the settings window (`SettingsWindow.swift`),
    /// posted for the same reason: the window lives in this process and a view
    /// has no handle on `AppDelegate`.
    static let panelOpenSettings = Foundation.Notification.Name("bob.panelOpenSettings")
    /// Open the settings window at one row (its id as the object), flashing
    /// it: a Needs you proposal's press and Lead Agents' open request.
    static let panelOpenSettingsRow = Foundation.Notification.Name("bob.panelOpenSettingsRow")
    /// Jump — from a row, a card, or "Open in editor" — is the user sending
    /// their attention to the editor. The panel yields so it is not covering
    /// the answer.
    static let panelDidJump = Foundation.Notification.Name("bob.panelDidJump")
    /// Jump to a session Dark Army itself hosts. The object is the session id.
    /// The panel selects that row so the agent's full pane — the live
    /// terminal — is the thing on screen, and does **not** yield: there is
    /// no editor window to uncover.
    static let panelShowSession = Foundation.Notification.Name("bob.panelShowSession")
    /// A card detail asking the main panel to reveal an exact current card.
    static let panelShowCard = Foundation.Notification.Name("bob.panelShowCard")
    /// The Inbox's Open log press asking for the access-log window
    /// (`AccessLogWindow.swift`), `panelOpenSettings`'s copy and for its
    /// reason: the window is this process's and a view has no handle on
    /// `AppDelegate`.
    static let panelOpenAccessLog = Foundation.Notification.Name("bob.panelOpenAccessLog")
    /// The top bar's Flags press asking for the Flags window
    /// (`FlagsWindow.swift`), `panelOpenAccessLog`'s copy and for its reason:
    /// the window is this process's and a view has no handle on `AppDelegate`.
    static let panelOpenFlags = Foundation.Notification.Name("bob.panelOpenFlags")
    /// Open the Hard rules window on one root (the notification's object),
    /// with where the press came from in `userInfo["via"]`
    /// (`requestHardRules`); `panelOpenFlags`' copy and for its reason.
    static let panelOpenHardRules = Foundation.Notification.Name("bob.panelOpenHardRules")
}

/// Ask the main panel to open the Hard rules window on `root`. `via` is one
/// of `settings`, `goal_card`, `card_window`, `maintenance`,
/// `start_when_planned`, `composer` (`panel_analytics.HARD_RULES_VIA`).
func requestHardRules(root: String, via: String) {
    guard !root.isEmpty else { return }
    NotificationCenter.default.post(name: .panelOpenHardRules, object: root,
                                    userInfo: ["via": via])
}

/// Ask the main panel to put this session's row in front, on the Agents tab,
/// opened on its default detail tab (no terminal request). The Worktrees
/// tab's in-progress rows use it.
func requestShowSession(_ sessionId: String) {
    NotificationCenter.default.post(name: .panelShowSession, object: sessionId)
}

/// The exact Done scope a person confirmed: every project (`root` nil) or
/// one. Count alone is not a token: one card can leave while another enters
/// and preserve it.
struct BulkClearDoneScope: Equatable {
    let count: Int
    let token: String
    var root: String? = nil
    var project = ""
    /// Words only, never part of the comparison. `displayName` is the
    /// project told apart from a namesake; `live` is nil where unknown.
    var displayName = ""
    var live: Int? = nil
    var retired = 0

    init(board: Board) {
        count = board.doneCount
        token = board.doneClearToken
        live = board.doneLive
        retired = board.doneScopes.reduce(0) { $0 + $1.retired }
    }

    init(_ scope: DoneScope, among scopes: [DoneScope] = []) {
        count = scope.count
        token = scope.token
        root = scope.root
        project = scope.project
        displayName = DoneScopeMenu.name(
            scope.project, root: scope.root,
            among: scopes.map { ($0.project, $0.root) })
        live = scope.live
        retired = scope.retired
    }

    private init(goneFrom scope: BulkClearDoneScope) {
        count = 0
        token = ""
        root = scope.root
        project = scope.project
        displayName = scope.displayName
    }

    /// The same kind of scope as the board holds it now.
    func current(in board: Board) -> BulkClearDoneScope {
        guard let root else { return BulkClearDoneScope(board: board) }
        guard let scope = board.doneScopes.first(where: { $0.root == root })
        else { return BulkClearDoneScope(goneFrom: self) }
        return BulkClearDoneScope(scope, among: board.doneScopes)
    }

    static func == (a: BulkClearDoneScope, b: BulkClearDoneScope) -> Bool {
        a.root == b.root && a.count == b.count && a.token == b.token
    }

    /// The "shown under Live" sentence, or nothing where unknown.
    private var liveSentence: String {
        live.map { " \($0) of them are shown under Live." } ?? ""
    }

    var warning: String {
        guard root != nil else {
            return "This includes all \(count) Done items across projects, "
                + "outside this search, and outside the recent-card window."
                + liveSentence
        }
        let left = retired > 0 ? ", and \(retired) have already left Live" : ""
        let shown = live.map {
            " \($0) of them are shown under Live\(left)."
        } ?? ""
        return "This deletes all \(count) finished cards of \(displayName), "
            + "including ones outside this search.\(shown) "
            + "Other projects' cards are not touched."
    }

    var finalWarning: String {
        let ending = " There is no undo. Outcome evidence and measurements "
            + "remain in history."
        guard root != nil else {
            return "This deletes all \(count) finished cards across projects, "
                + "including ones outside this search." + liveSentence + ending
        }
        return warning + ending
    }

    var question: String {
        root == nil ? "Clear finished cards in every project?"
                    : "Clear the finished cards of \(displayName)?"
    }

    var finalWord: String { "Clear \(count)" }
}

/// The order and names of **Clear done in one project**.
enum DoneScopeMenu {
    /// The single filtered project first, then by name.
    static func ordered(_ scopes: [DoneScope],
                        filter: Set<String>) -> [DoneScope] {
        let only = filter.count == 1 ? filter.first : nil
        return scopes.sorted { a, b in
            let first = a.project == only, second = b.project == only
            if first != second { return first }
            let order = a.project.localizedCaseInsensitiveCompare(b.project)
            if order != .orderedSame { return order == .orderedAscending }
            return a.root < b.root
        }
    }

    /// A name two projects share is said with its folder.
    static func name(_ project: String, root: String,
                     among others: [(project: String, root: String)]) -> String {
        let twins = others.filter { $0.project == project && $0.root != root }
        if twins.isEmpty { return project }
        func parent(_ path: String) -> String {
            ((path as NSString).deletingLastPathComponent as NSString)
                .lastPathComponent
        }
        let folder = twins.contains { parent($0.root) == parent(root) }
            ? root : parent(root)
        return "\(project) — \(folder)"
    }

    static func title(_ scope: DoneScope, among scopes: [DoneScope]) -> String {
        let shown = name(scope.project, root: scope.root,
                         among: scopes.map { ($0.project, $0.root) })
        return "\(shown) (\(scope.count))…"
    }
}

/// How long a held press waits with Undo (`LookPresses`).
enum BoardUndoOffer {
    static let seconds: Double = 5
}

/// The question, the request, then the authoritative snapshot. The HTTP
/// answer does not remove cards from the view.
enum BulkClearDoneGate: Equatable {
    case idle
    case asking(BulkClearDoneScope)
    case requesting(BulkClearDoneScope)
    case awaitingSnapshot(BulkClearDoneScope)
}

/// Everything the board holds that is not a card: which project is shown, which
/// card is open in the detail sheet, which Start is armed, which Delete is armed,
/// and which cards are waiting on a session to appear.
///
/// **The arm lives here and nowhere else.** Two copies of a gate is not a gate —
/// that is `RowActions`' lesson, learned when keyboard state kept its own copy
/// and would have armed an invisible one while the button still said "Stop".
@MainActor
final class BoardState: ObservableObject {
    /// The few fields the window's top views read, as their own observable
    /// (`BoardPanelMirror`): a search keystroke redraws the board alone.
    lazy var panelMirror = BoardPanelMirror(board: self)

    /// These two seams are used by the async editor and tested with actual
    /// ragged responses. A late response gets no authority over another draft.
    @discardableResult
    func applyOutcomeReport(_ report: OutcomeReport, cardId: String,
                            expectedRevision: Int) -> Bool {
        guard editing == cardId,
              expectedRevision >= editor.draft.outcomeRevision,
              !report.available || report.matches(cardId: cardId, revision: expectedRevision) else { return false }
        guard report.available else { return true }
        if let current = report.card {
            // First load fills the boxes. A later, newer report refills
            // them only while the boxes still hold exactly what was loaded
            // — a plan attaching mid-edit seeds the objective on the
            // daemon, and untouched boxes should show that rather than
            // hold the old empties until a Save is refused; a typed word
            // is never replaced.
            let untouched = editor.draft.outcomeLoaded
                && editor.draft.outcome == editor.draft.outcomeAsLoaded
                && current.revision > editor.draft.outcomeRevision
            if !editor.draft.outcomeLoaded || untouched {
                editor.draft.outcome = current.objective
                editor.draft.outcomeAsLoaded = current.objective
                editor.draft.outcomeRevision = current.revision
                editor.draft.outcomeLoaded = true
            }
        }
        return true
    }

    @discardableResult
    func applyOutcomeDecision(_ reply: OutcomeActionReply, cardId: String,
                              expectedRevision: Int) -> Bool {
        guard editing == cardId, editor.draft.outcomeRevision == expectedRevision else { return false }
        if reply.ok, let revision = reply.revision {
            editor.draft.outcomeRevision = revision
        } else {
            refusals[cardId] = reply.detail
        }
        return true
    }

    /// The ticked projects. **Empty means every project**, exactly as the old
    /// single-choice `""` did. `""` is a real member here — the "Other" pile,
    /// cards in no nameable workspace — and `Set([""])` is a selection, which
    /// is what finally distinguishes "Other" from "All projects" (the old
    /// `Picker` tagged both `""` and selecting Other silently showed
    /// everything). Every filter goes through `showsProject(_:)` so that
    /// distinction cannot be re-lost one call site at a time.
    @Published var outcomeSaving = false
    /// Changing it **keeps** the picked cards: a person who picks some, looks
    /// at another project and comes back finds them where they left them. The
    /// bar counts what is hidden and never sends it (`BoardPickActions`).
    @Published var projectFilter: Set<String>
    /// The board columns a person has flipped away from `BoardRowFold`'s
    /// default, never the folded set itself. Seeded from the habit file
    /// (never saved is every column open), saved on every toggle.
    @Published var columnFlips: Set<String>
    /// The stage a narrow window shows. Kept while the panel runs, not stored.
    @Published private(set) var stage = BoardColumn.inProgress
    /// The strip pressed or revealed last: the width rule keeps it open.
    @Published private(set) var lastOpened: BoardColumn?
    /// The cards named by the one need-you list (`NeedsYou.items`): every
    /// column's coral number is counted from these.
    @Published var needsYouCards: Set<String> = []
    /// A window too narrow for columns (`WindowLayout.foldBelow`).
    @Published var windowNarrow = false
    /// The cards whose own state waits for the person, as the last redraw
    /// ordered them (`BoardVisible.Slot`); a move up or down stays in its half.
    var waitingCards: Set<String> = []
    /// Done's cards that are finished with (`BoardDoneTail`).
    var finishedCards: Set<String> = []
    /// The two folds at the end of Done.
    @Published var mergedOpen = false
    @Published var olderOpen = false
    /// The branches no card owns, under Done's cards.
    @Published var branchesOpen = true
    /// The Ship panel beside the columns.
    @Published var shipOpen = false
    /// The goal whose line stands in full; empty is the first running one.
    @Published var goalShown = ""
    /// The board's shape as last drawn, for `board_viewed`.
    var drawnLayout = "columns"
    /// A queue's order as a drop left it, by project, until the board reports
    /// it (`BoardQueueRules`).
    @Published private(set) var queueHeld: [String: BoardQueueRules.Held] = [:]
    /// Settings ▸ Board ▸ Show the board as lines (`BoardRowDensity`), as the
    /// panel last heard it on the context push; `PanelView` keeps it current.
    @Published var compactCards = false

    init() {
        // Seed from the panel's own habit file. Deliberately *not* pruned
        // against live projects: the first snapshot arrives after launch, so
        // an early clean would erase every tick on every start. A stale tick
        // stays visible (and individually clearable) through the menu's
        // union rule in `projectFilterItems`.
        projectFilter = Set(PanelPlacement.boardProjects() ?? [])
        // Never saved, or nothing in it is a column: every column stands
        // open, Done included, which holds cards that wait for the person.
        let stored = PanelPlacement.boardColumnFlips()
        let flips = BoardRowFold.decode(stored)
        columnFlips = stored == nil || (flips.isEmpty && stored != []) ? ["done"] : flips
        epicFolds = Set(PanelPlacement.boardEpicFolds() ?? [])
        // The DRAFTS button has to be right on the first frame, not after the
        // first autosave tick.
        drafts = CardDrafts.all()
    }

    deinit {
        autosaveTimer?.invalidate()
    }

    /// Whether the filter admits this project. Empty set admits everything.
    func showsProject(_ name: String) -> Bool {
        projectFilter.isEmpty || projectFilter.contains(name)
    }

    /// The one ticked project, or nil under zero or several ticks. The lane
    /// header and the card chip key off this — "the picker has just said the
    /// project" is only true with exactly one tick.
    var singleProject: String? {
        projectFilter.count == 1 ? projectFilter.first : nil
    }

    func toggleProjectFilter(_ name: String) {
        if projectFilter.contains(name) {
            projectFilter.remove(name)
        } else {
            projectFilter.insert(name)
        }
        PanelPlacement.saveBoardProjects(projectFilter.sorted())
    }

    /// Widen the filter so `name`'s cards show, keeping every other tick — a
    /// banner reveal must not erase a persisted selection. An empty set
    /// already shows everything and stays empty, because inserting into it
    /// would *narrow* the board to one project.
    func includeProjectInFilter(_ name: String) {
        guard !showsProject(name) else { return }
        projectFilter.insert(name)
        PanelPlacement.saveBoardProjects(projectFilter.sorted())
    }

    /// Show one project alone — the project picker's row press and ⌘1…⌘9.
    func soloProjectFilter(_ name: String) {
        projectFilter = [name]
        PanelPlacement.saveBoardProjects([name])
    }

    func clearProjectFilter() {
        projectFilter = []
        PanelPlacement.saveBoardProjects([])
    }

    /// Whether this row is drawn folded right now. The rail's rule
    /// (`PanelView.isCollapsed`): **a search overrides a fold**, because a
    /// match hidden behind a heading is indistinguishable from no match.
    /// `reveal(_:)` writes the `#card` query, so `query` is non-empty during
    /// a reveal and the revealed card's row draws open with no
    /// reveal-specific fold code; clearing the search brings the folds back.
    func rowFolded(_ column: BoardColumn) -> Bool {
        BoardRowFold.drawnFolded(column.rawValue, flipped: columnFlips,
                                 searching: !query.isEmpty)
    }

    /// A press on a row's heading. Disarms, because moving on disarms;
    /// flips the row and saves the flipped set, in `rows` order, to the
    /// habit file — the same synchronous small merge write
    /// `toggleProjectFilter` makes.
    func toggleRowFold(_ column: BoardColumn) {
        disarm()
        columnFlips = BoardRowFold.toggled(column.rawValue, flipped: columnFlips)
        PanelPlacement.saveBoardColumnFlips(BoardRowFold.encode(columnFlips))
        // A column folded by hand is no longer the one asked for last.
        if lastOpened == column, BoardRowFold.folded(column.rawValue, flipped: columnFlips) {
            lastOpened = nil
        }
    }

    /// Put one column in front of the person whatever the board's shape: the
    /// stage of a narrow window, the open column of a wide one. A fold is
    /// taken back. A strip's press, a reveal and the map come through here.
    func show(stage column: BoardColumn) {
        if BoardRowFold.folded(column.rawValue, flipped: columnFlips) { toggleRowFold(column) }
        if stage != column { stage = column }
        if lastOpened != column { lastOpened = column }
    }

    /// Hold a project's queue as the drop left it until the board reports it,
    /// the Mac refuses, or the wait is over.
    func holdQueue(_ project: String, _ held: BoardQueueRules.Held) {
        queueHeld[project] = held
        Task { @MainActor [weak self] in
            try? await Task.sleep(for: .seconds(BoardQueueRules.holdSeconds))
            if self?.queueHeld[project] == held { self?.queueHeld[project] = nil }
        }
    }

    /// Let go of the held orders the board now reports or refused.
    func settleQueue(with board: Board, now: Date = Date()) {
        let kept = queueHeld.filter { project, held in
            !BoardQueueRules.released(
                held, reported: board.queued(in: project).reversed().map(\.id),
                refused: !(refusals[held.moved] ?? "").isEmpty, now: now)
        }
        if kept != queueHeld { queueHeld = kept }
    }

    /// A press on an epic heading: fold it or open it, and save the folds for
    /// the epics the board still knows.
    func toggleEpicFold(_ epicId: String, known: Set<String>) {
        epicFolds = BoardEpics.pruned(BoardEpics.toggled(epicFolds, epicId),
                                      known: known.union([epicId]))
        PanelPlacement.saveBoardEpicFolds(BoardEpics.encode(joined: epicFolds).split(separator: ",").map(String.init))
    }

    /// One `board_start_epic`, once its question is answered
    /// (`EpicHeading`); the daemon's words, including what it left
    /// behind, are drawn under the heading whether or not the press landed.
    func startEpic(_ epicId: String, client: DaemonClient) {
        PanelUsage.shared.cardVerb(.startEpic, via: .menu, column: nil)
        refusals[epicId] = ""
        Task { @MainActor in
            let result = await client.boardStartEpic(epicId)
            refusals[epicId] = result.detail
            await client.refresh()
        }
    }

    /// Put a card into an epic (or out of any with an empty id), a person's
    /// placement.
    func moveCardToEpic(_ cardId: String, epicId: String, before: String = "",
                        client: DaemonClient) {
        Task { @MainActor in
            let result = await client.boardEpicMove(cardId: cardId, epicId: epicId,
                                                    before: before)
            if !result.ok { refusals[cardId] = result.detail }
            await client.refresh()
        }
    }

    /// "New epic from this card": make "New epic" holding the card and open
    /// its name field.
    func createEpic(from card: BoardCard, client: DaemonClient) {
        Task { @MainActor in
            let result = await client.boardEpicCreate(root: card.root, title: "New epic",
                                                      cardIds: [card.id])
            if result.ok {
                renamingEpic = result.detail
            } else {
                refusals[card.id] = result.detail
            }
            await client.refresh()
        }
    }

    func renameEpic(_ epicId: String, to title: String, client: DaemonClient) {
        renamingEpic = nil
        let name = title.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else { return }
        Task { @MainActor in
            _ = await client.boardEpicRename(epicId, title: name)
            await client.refresh()
        }
    }

    func deleteEpic(_ epicId: String, client: DaemonClient) {
        Task { @MainActor in
            _ = await client.boardEpicDelete(epicId)
            await client.refresh()
        }
    }

    /// Whether this row draws its cards as lines (`BoardRowDensity`).
    func rowCompact(_ column: BoardColumn) -> Bool {
        BoardRowDensity.compact(column.rawValue, enabled: compactCards)
    }

    /// Filter over title, summary and prompt. Empty is no filter.
    @Published var query = ""
    /// What the filters in the search field keep (`BoardFacets`). Memory only:
    /// a launch starts unfiltered.
    @Published var facets = BoardFacets.Selection()
    /// Only one goal's cards: the goal card's id, empty for none.
    @Published var goalFilter = ""
    /// How many cards the words and filters leave, for the toolbar's line.
    @Published var matchCount = 0

    /// The goal a card belongs to: a goal card's own id, else the one it was
    /// filed under; empty for none.
    nonisolated static func goal(of card: BoardCard) -> String {
        card.kind == "goal" ? card.id
            : card.goalId.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Words or filters narrow the board; the project is another choice.
    var searching: Bool {
        !query.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            || !facets.isEmpty || !goalFilter.isEmpty
    }

    /// Whether words, filters and the project all let this card show.
    func shows(_ card: BoardCard) -> Bool {
        showsProject(card.project) && keepsFacets(card) && matches(card)
    }

    /// Clear search: words, filters and the goal go, the project stays.
    func clearSearch() {
        query = ""
        if !goalFilter.isEmpty { setGoal("") }
        clearFacets()
    }

    /// Escape while typing: the words go, a named card's label stays.
    func clearWords() {
        if CardToken.parseAll(query) == nil { query = "" }
    }

    func setGoal(_ id: String) {
        goalFilter = goalFilter == id ? "" : id
        noteFilter("goal", on: !goalFilter.isEmpty)
    }

    /// A project ticked or let go in the filter list or by its label.
    func filterProject(_ name: String) {
        if projectFilter == [name] { clearProjectFilter() } else { toggleProjectFilter(name) }
        noteFilter("project", on: projectFilter.contains(name))
    }

    /// Never which project or goal: the value is always `other`.
    private func noteFilter(_ facet: String, on: Bool) {
        PanelAnalytics.track("board_filter_changed", [
            "facet": facet, "value": "other", "on": on,
            "active": facets.activeCount + projectFilter.count + (goalFilter.isEmpty ? 0 : 1),
        ])
    }

    /// Everything narrowing the board, as the search field's labels.
    func searchTokens(cards: [BoardCard]) -> [BoardSearchTokens.Token] {
        BoardSearchTokens.tokens(facets: facets, projects: projectFilter.sorted(),
                                 goal: goalFilter, query: query, cards: cards,
                                 areaName: Areas.name)
    }

    /// One label taken away writes back where it came from.
    func remove(_ token: BoardSearchTokens.Token) {
        switch token.kind {
        case .facet(let facet, let value): toggleFacet(facet, value)
        case .project(let name): filterProject(name)
        case .goal: setGoal("")
        case .card: query = ""
        }
    }

    /// Whether the Filter keeps this card. A `#card` search names exactly the
    /// cards it names, so it **bypasses** the Filter: a banner's reveal must
    /// never land on an emptied board.
    func keepsFacets(_ card: BoardCard) -> Bool {
        if CardToken.parseAll(query) != nil { return true }
        guard goalFilter.isEmpty || Self.goal(of: card) == goalFilter else { return false }
        if facets.isEmpty { return true }
        return BoardFacets.keeps(
            facets, source: card.source, kind: card.kind, area: card.area,
            tool: card.tool,
            needsYou: BoardFacets.needsYou(
                decisionDue: card.decisionDue,
                manualCheckDue: card.manualCheckDue,
                awaitsReview: card.awaitsReview,
                refused: !card.dispatchError.isEmpty,
                startAsked: !card.startAskId.isEmpty))
    }

    /// One choice in the Filter's menu or its chip's ×. Counted, by facet
    /// and closed-list value only (`board_filter_changed`).
    func toggleFacet(_ facet: BoardFacets.Facet, _ value: String) {
        let on = facets.toggle(facet: facet, value: value)
        PanelAnalytics.track("board_filter_changed", [
            "facet": BoardFacets.eventFacet(facet),
            "value": BoardFacets.eventValue(facet, value),
            "on": on,
            "active": facets.activeCount,
        ])
    }

    /// Clear Filters.
    func clearFacets() {
        guard !facets.isEmpty else { return }
        facets.clear()
        PanelAnalytics.track("board_filter_changed", [
            "facet": "clear", "value": "none", "on": false, "active": 0,
        ])
    }

    /// Whether the board search field has the caret. PanelView folds this
    /// into `keys.editing` so letters typed here are not S/D/R on a row.
    @Published var searchFocused = false
    /// The id of the card whose face switcher holds keyboard focus, or `nil`
    /// where none does. PanelView folds it to `KeyRouter.controlFocused` so
    /// the key monitor lets ← / → / Space / Return / Escape reach the row
    /// instead of consuming them as triage. Not `searchFocused`: Escape on
    /// `editing` clears the board search, and a focused switcher must not.
    ///
    /// An identity, not a bool, on purpose: every card face reports through
    /// `noteSwitcherFocus`, and a snapshot that rebinds, reorders or recycles
    /// *another* card's tile fires that tile's disappearance — a bool would
    /// be cleared while the focused row still draws its ring, and the monitor
    /// would eat the arrows. The same shape settles focus moving straight
    /// from one face to another: two `onChange(of: focused)` land in one
    /// transaction, and the release from the old card cannot undo the claim
    /// of the new one.
    @Published var switcherFocused: String? = nil

    /// A card face's switcher took (`true`) or let go of (`false`) the
    /// keyboard. A claim always lands; a release lands only from the card
    /// that holds the slot.
    ///
    /// **Assigned only when the holder changes.** Every tile's switcher
    /// reports a release from `onDisappear`, and a lazy grid tears tiles down
    /// on every scroll step — a `@Published` assignment publishes even when
    /// it writes the value already held, and every tile, every row and the
    /// whole panel observe this object, so an unguarded `nil = nil` re-ran
    /// the board once per tile that scrolled out of view (measured: 42
    /// republishes in a 6,000pt scroll). That was the board's scroll stutter.
    func noteSwitcherFocus(card id: String, focused: Bool) {
        let next = Self.switcherFocus(after: switcherFocused, card: id,
                                      focused: focused)
        if next != switcherFocused { switcherFocused = next }
    }

    /// The pure rule behind `noteSwitcherFocus`, tabled in
    /// `ProviderSwitchTests`.
    nonisolated static func switcherFocus(after current: String?, card id: String,
                                          focused: Bool) -> String? {
        if focused { return id }
        return current == id ? nil : current
    }
    /// A press somewhere else in the panel asking the board to put one card
    /// in front of the reader — the pipeline band's ⌗, the detail header's
    /// `card ⌗` chip, a banner. Carries a sequence number, `CardFocusRouter`'s
    /// shape, so two presses on the same card both land and the applier can
    /// tell a new request from the one it already served. `BoardView` is the
    /// only reader and answers it with `reveal`: narrow, scroll, glow. It is
    /// a request to the board, never a filter by itself — the narrowing it
    /// causes is written by the applier, in one place, so a press cannot
    /// leave the board narrowed to a card it never scrolled to.
    @Published var revealRequest: CardRevealRequest?
    private var revealSeq = 0
    /// Open the Checks window on one check file — the card window's
    /// **Open in Checks**. Set once by the app delegate, which owns the window.
    var onOpenManualCheck: ((String) -> Void)?

    func requestReveal(_ cardId: String) {
        revealSeq += 1
        revealRequest = CardRevealRequest(id: cardId, seq: revealSeq)
    }

    /// A line's WAITS mark: narrow the board to the cards this one waits
    /// on. One card is an ordinary reveal (narrow, scroll, glow); several
    /// ride the same `#card` phrase with every id in it, applied by
    /// `BoardView` like a reveal so the narrowing has one writer.
    @Published var filterRequest: CardFilterRequest?

    func requestFilter(_ cardIds: [String]) {
        let ids = cardIds.filter { !$0.isEmpty }
        guard !ids.isEmpty else { return }
        if ids.count == 1 { requestReveal(ids[0]); return }
        revealSeq += 1
        filterRequest = CardFilterRequest(ids: ids, seq: revealSeq)
    }

    /// The card a reveal has just scrolled into view, if
    /// one is still glowing. Cleared on a timer by the applier — a highlight
    /// that never fades is a selection, and this board has none: it says
    /// "here it is", once, and then gets out of the way.
    @Published var revealedCard: String?
    /// The card open in the detail sheet, or `BoardState.newCard` for the
    /// composer. One surface for both: "show me everything about this card" and
    /// "let me change it" are the same screen, and splitting them meant a card
    /// whose whole prompt was three clipped lines had no place that showed it.
    @Published var editing: String?
    /// The one card whose Start is armed. Selecting anything else disarms it.
    @Published var armed: String?
    /// The card whose window is asking what should change (`AnotherPass`).
    @Published var reopenAsk: String?
    /// What has been typed into that box, by card. **Not published**: a
    /// keystroke must redraw the box alone, never the board.
    var reopenDrafts: [String: AnotherPass.Draft] = [:]
    /// The one card whose **START HERE** is armed. A separate slot from
    /// `armed` on purpose: they are different places for the terminal to
    /// open, and one slot would let arming Start silently re-aim a pending
    /// HERE (or the other way around) and spawn in the editor after a
    /// press that asked for Dark Army's own terminal.
    @Published var armedHere: String?
    /// The one card whose **Delete** is armed. A separate slot from `armed` on
    /// purpose: they are different verbs with different consequences, and one
    /// slot would let arming Start silently re-aim a pending Delete. Deletion is
    /// the only irreversible thing on this board — there is no archive, the
    /// store says so — so it gets the same arm-then-confirm as Stop and Wrap up.
    @Published var deleteArmed: String?
    /// The one card whose **Done** is armed. A third slot for `deleteArmed`'s
    /// stated reason — one slot would let arming any of these silently re-aim
    /// the others — and it exists at all because moving a card into Done also
    /// types `/clear` into the live session bound to it. `/clear` has no undo,
    /// and every other `/clear` in this app is armed first (`WrapUpBar`, Stop,
    /// Retire, and Delete on this very card). Armed **only** where the press
    /// would really reach a session: see `BoardCardView.doneClears`.
    @Published var doneArmed: String?
    /// The card whose window draws Done in its header: a dashboard Done
    /// press that arms nothing. `dashboardAsks` counts every dashboard press,
    /// so a window already open drops a Delete armed before it.
    @Published private(set) var donePinned: String?
    @Published private(set) var dashboardAsks = 0

    func dashboardOpened(_ cardId: String, pinDone: Bool) {
        donePinned = pinDone ? cardId : nil
        dashboardAsks += 1
    }
    /// The one card whose **MERGE** is armed, and the one whose **Fix** is.
    /// Their own slots for `deleteArmed`'s stated reason: MERGE moves the
    /// project's main line and Fix starts an assistant, different acts, and
    /// one slot would let arming either silently re-aim the other or any of
    /// the above. Armed only on a Done card (`CardMerge.offered`); the
    /// daemon re-checks everything at the press.
    @Published var mergeArmed: String?
    @Published var fixArmed: String?
    /// Review & merge pressed once and awaiting the confirm (it ends in a merge).
    @Published var reviewMergeArmed: String?
    /// Clear finished cards asks one question. Count and exact membership ride
    /// with it and are re-checked in SQLite.
    @Published var clearDoneGate = BulkClearDoneGate.idle
    /// A bulk refusal cannot live on a card: every Done card may be gone, so it
    /// has a line of its own in the column chrome.
    @Published var clearDoneRefusal = ""
    /// Where the question is drawn: at Done's three dots, at its foot, or at
    /// the board's top edge where neither is on screen.
    enum ClearDonePlace { case heading, foot, edge }
    var clearDonePlace = ClearDonePlace.heading
    /// What became of merging several cards. It stays until the person
    /// closes it; a board, a page or a minute later it is still here.
    @Published var mergeRun: BoardMergeRun?

    var clearingDone: Bool {
        switch clearDoneGate {
        case .requesting, .awaitingSnapshot: return true
        default: return false
        }
    }
    /// Cards whose Start was confirmed and whose session has not appeared yet.
    /// Cleared by the **snapshot**, never by the HTTP 200 — a 200 only says the
    /// daemon accepted the verb, and the session takes seconds to arrive. That
    /// is `RowActions.stopping`'s reasoning, and it applies here for longer.
    @Published var starting: Set<String> = []
    /// Cards whose Start request is still on the wire. `reconcile` never
    /// takes a card out of `starting` while it is here: a stream frame that
    /// lands before the daemon has answered does not show `dispatching` yet,
    /// and clearing on it re-enabled Start a second after the press, so the
    /// person could not tell whether the click had registered.
    private(set) var startRequests: Set<String> = []
    /// Cards whose **Delete** was confirmed and whose removal has not reached a
    /// snapshot yet. `starting`'s sibling and cleared the same way — by the
    /// board, never by the HTTP 200, which only says the daemon took the verb.
    /// Until then the card fades, spins and stops taking presses, because the
    /// alternative is a second and a third press at a card that is already
    /// going.
    @Published var deleting: Set<String> = []
    /// Cards whose **Refine** was pressed and whose `refineState` has not
    /// reached a snapshot yet. `starting`'s sibling in every particular:
    /// optimistic about the spinner only, taken back on a refusal, otherwise
    /// reconciled against the snapshot's own `refineState`.
    @Published var refining: Set<String> = []
    /// Cards whose Review & merge, MERGE, Fix, Review or move (Done) was
    /// confirmed and which the daemon has not visibly picked up yet. `starting`'s
    /// sibling: the confirm disarms at once, so without this the button
    /// sprang back to its live, pressable face until the next snapshot —
    /// a press that read as one that did not register. Each holds the
    /// card's merge facts as drawn at the press (`VerbPress.mark`); a
    /// snapshot whose facts differ is the daemon taking it, a refusal
    /// takes it back at once, and `verbPressPatience` lets go of one no
    /// snapshot ever answers.
    @Published var verbPressed: [String: VerbPress] = [:]
    struct VerbPress: Equatable {
        let mark: String
        let at: Date
    }
    static let verbPressPatience: TimeInterval = 60

    /// The facts a merge verb's pickup changes: any of them moving means
    /// the daemon has the press (running, merging, merged, refused into a
    /// state, the card moved).
    nonisolated static func verbMark(_ c: BoardCard) -> String {
        [c.column, c.mergeState, c.mergeLine, c.reviewVerdict,
         String(c.reviewRunning), String(c.reviewMergeRunning),
         String(c.mergeFixRunning), String(c.mergeOffered),
         String(c.reviewMergeOffered)].joined(separator: "|")
    }

    /// Hold `card`'s verbs until the snapshot shows this one picked up
    /// (`verbPressed`).
    func markVerb(_ card: BoardCard) -> VerbPress {
        let id = card.id
        let press = VerbPress(mark: Self.verbMark(card), at: Date())
        verbPressed[id] = press
        Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds:
                UInt64(Self.verbPressPatience * 1_000_000_000))
            if self?.verbPressed[id] == press { self?.verbPressed[id] = nil }
        }
        return press
    }

    func releaseVerb(_ cardId: String, _ press: VerbPress) {
        if verbPressed[cardId] == press { verbPressed[cardId] = nil }
    }

    /// Send one confirmed verb for `card`, holding its buttons
    /// disabled until the snapshot shows it picked up (`verbPressed`).
    func sendVerb(_ card: BoardCard, client: DaemonClient,
                       _ call: @escaping @MainActor () async -> ActionResult,
                       after: (@MainActor () async -> Void)? = nil) {
        let id = card.id
        refusals[id] = ""
        let press = markVerb(card)
        Task { @MainActor in
            let result = await call()
            if !result.ok {
                refusals[id] = result.detail
                releaseVerb(id, press)
            }
            await client.refresh()
            await after?()
        }
    }
    /// The chosen card and the picked ones (`BoardPick`).
    @Published var pick = BoardPick()
    /// The card under the quick look.
    @Published var look: String?
    /// Why the last press for several cards was turned down, in the bar until
    /// the next press or Cancel.
    @Published var pickRefusal = ""
    /// A press for several cards is on its way.
    @Published var pickSending = false
    /// The board's keys, from the monitor to the board; nothing is drawn for
    /// a press that changes nothing.
    let keyPresses = PassthroughSubject<BoardKeys.Action, Never>()
    /// The open columns and their cards as they stand on screen, asked for
    /// when a key or a click needs them. The board sets it.
    var columnsOnScreen: (() -> [BoardPick.Column])?
    /// Rows the person opened past `BoardVisible.rowTileCap` with
    /// "show all". View state for this window only: a fresh panel starts
    /// every long row short again.
    @Published var expandedRows: Set<BoardColumn> = []
    /// The one question a board card is asking before a press that cannot be
    /// taken back: start without a plan, start the changed plan, done while
    /// a session is at work, a merge nobody reviewed, remove. One at a time;
    /// the newest replaces it, and it never expires.
    @Published var cardAsk: BoardCardAsk?
    private var askSeq = 0
    private var answeredAsk = 0

    func askCard(_ question: BoardCardAsk) {
        askSeq += 1
        var question = question
        question.seq = askSeq
        cardAsk = question
    }

    /// Whether this is the first answer to `question`; a held key on a
    /// fading pop-up must not act twice.
    func answer(_ question: BoardCardAsk) -> Bool {
        guard question.seq > answeredAsk else { return false }
        answeredAsk = question.seq
        if cardAsk?.seq == question.seq { cardAsk = nil }
        return true
    }

    /// Which verb each card's refusal belongs to (`refusals`).
    @Published var refusedVerbs: [String: CardVerb] = [:]

    /// A refusal in words, kept against its press until that verb is pressed
    /// again or it is put away. An empty reason is still a refusal.
    func refuse(_ cardId: String, _ words: String, press: CardVerb? = nil) {
        refusals[cardId] = words.isEmpty ? "Dark Army said no" : words
        refusedVerbs[cardId] = press
        retryOffers[cardId] = nil
    }
    /// The daemon's own words for a refusal, per card. Nothing else on screen
    /// moves when a launch does not happen, so a discarded `detail` reads as a
    /// press that did not register.
    @Published var refusals: [String: String] = [:]
    /// A Retry the Mac's refusal makes sense of, per card
    /// (`RefusalRecovery.move == .offerRetry`): the verb and the kind of
    /// refusal. Drawn beside `refusals[id]` and cleared with it. A Retry on
    /// Start arms Start's own confirmation and never sends by itself.
    struct RetryOffer: Equatable {
        let verb: String
        let code: String
    }
    @Published var retryOffers: [String: RetryOffer] = [:]
    /// The epics a person folded (`BoardEpics`), persisted to the habit file.
    @Published var epicFolds: Set<String> = []
    /// The epic whose heading is showing its name field.
    @Published var renamingEpic: String?
    /// The drag hover target and its drop-time latch. A plain `let`: its
    /// changes fan out per row (`BoardRowDrag`) and never publish this object.
    let drag = BoardDragState()
    /// The card window's draft, staged files and staging count. A plain
    /// `let` for the same reason: typing publishes `editor`, not this object.
    let editor = CardEditorState()
    /// Every composer shares `newCard`, so a late Prepare result must not
    /// land in the next draft. Identity for an in-flight Task, not a draw.
    var prepareGeneration: UInt = 0
    /// Staging folder for the open composer's copies. Minted per open, and
    /// it stays the folder name for the card's life — nothing renames it
    /// on save, so there is no rename race with the daemon.
    var stagingId = ""
    /// Composer create is on the wire. The sheet stays open so a refusal
    /// can put the daemon's sentence back on the form with the copies
    /// still listed; Escape/Close are ignored so they cannot discard a
    /// folder the request still names.
    @Published var composerSaving = false
    /// Waiters for `waitForStaging`. Resumed when the count hits 0, or
    /// when the composer is discarded so a join cannot hang on a sheet
    /// that no longer exists.
    private var stagingWaiters: [CheckedContinuation<Void, Never>] = []
    /// Every stored composer draft, newest first — read from
    /// `card-drafts.json` and nowhere else. **No second count**: the DRAFTS
    /// button reads this list, nothing re-derives draft-ness from a snapshot
    /// field or a join, and the daemon has never heard of any of it.
    @Published var drafts: [CardDraft] = []
    /// Why deleting the drafts deleted nothing; put away by the person.
    @Published var draftNotice = ""
    /// Banks the open composer every `CardDrafts.autosaveInterval`. `[weak
    /// self]` in the closure form: a `Timer` holding `self` strongly would
    /// keep `BoardState` alive for the life of the run loop.
    private var autosaveTimer: Timer?

    static let newCard = "__new__"

    func arm(_ id: String?) {
        armed = id
        armedHere = nil
        deleteArmed = nil
        doneArmed = nil
        mergeArmed = nil
        fixArmed = nil
        reviewMergeArmed = nil
        resetClearDoneGate()
    }

    func armHere(_ id: String?) {
        armedHere = id
        armed = nil
        deleteArmed = nil
        doneArmed = nil
        mergeArmed = nil
        fixArmed = nil
        reviewMergeArmed = nil
        resetClearDoneGate()
    }

    func armDelete(_ id: String?) {
        deleteArmed = id
        armed = nil
        armedHere = nil
        doneArmed = nil
        mergeArmed = nil
        fixArmed = nil
        reviewMergeArmed = nil
        resetClearDoneGate()
    }

    func armDone(_ id: String?) {
        doneArmed = id
        armed = nil
        armedHere = nil
        deleteArmed = nil
        mergeArmed = nil
        fixArmed = nil
        reviewMergeArmed = nil
        resetClearDoneGate()
    }

    /// Arm MERGE on one card; any other armed verb is dropped.
    func armMerge(_ id: String?) {
        mergeArmed = id
        armed = nil
        armedHere = nil
        deleteArmed = nil
        doneArmed = nil
        fixArmed = nil
        reviewMergeArmed = nil
        resetClearDoneGate()
    }

    /// Arm Fix on one card; any other armed verb is dropped.
    func armFix(_ id: String?) {
        fixArmed = id
        armed = nil
        armedHere = nil
        deleteArmed = nil
        doneArmed = nil
        mergeArmed = nil
        reviewMergeArmed = nil
        resetClearDoneGate()
    }

    /// Arm Review & merge on one card; any other armed verb is dropped.
    func armReviewMerge(_ id: String?) {
        reviewMergeArmed = id
        armed = nil
        armedHere = nil
        deleteArmed = nil
        doneArmed = nil
        mergeArmed = nil
        fixArmed = nil
        resetClearDoneGate()
    }

    /// Anything that is not pressing the armed button counts as moving on, and
    /// moving on disarms — both gates, because a click elsewhere is not evidence
    /// for either of them.
    func disarm() {
        armed = nil
        armedHere = nil
        deleteArmed = nil
        doneArmed = nil
        mergeArmed = nil
        fixArmed = nil
        reviewMergeArmed = nil
        reopenAsk = nil
        resetClearDoneGate()
    }

    // MARK: - The card verbs, one copy

    /// Start, Refine and the column move, here rather than on the tile so
    /// the board tile and the card window press the same code
    /// (`plans/2026-09-20-simplify-card-details.md`). `client` is passed
    /// in, `openEditor(_:client:)`'s reason: this is view state, and a held
    /// client would leave every call site wondering which is in charge of a
    /// fetch. `BoardView`'s drag route keeps its own copies on purpose.
    ///
    /// Optimistic only about the *spinner*, never about the outcome: it is
    /// taken back the moment the daemon refuses, and otherwise held until
    /// the snapshot stops calling the card `dispatching`.
    func startCard(_ card: BoardCard, client: DaemonClient,
                   skipPlanGate: Bool = false, ownTerminal: Bool = false) {
        Task { @MainActor in
            let result = await dispatchStart(
                card.id, client: client, skipPlanGate: skipPlanGate,
                ownTerminal: ownTerminal)
            if !result.ok {
                if result.isPlanConfirmable && !skipPlanGate {
                    // The daemon gated what `startsUnplanned` could not see:
                    // `planPath` is set but the *file* is gone (a branch
                    // switch does that to plans/ routinely), so the armed
                    // label read "Really start?" and this press carried no
                    // flag. Fall into the same question the unplanned
                    // drop asks (`cardAsk`) —
                    // so the gate stays a confirmation rather than a wall.
                    // From the card window the board draws it at its top
                    // edge: the rare branch (the armed label carries the flag
                    // for the ordinary unplanned case).
                    // `!skipPlanGate` keeps a flagged press that still came
                    // back gated from looping; `ownTerminal` rides through
                    // so START HERE does not fall back to the editor.
                    askCard(BoardCardAsk(
                        cardId: card.id,
                        verb: result.isPlanChangedRefusal ? .startChanged
                                                          : .startUnplanned,
                        via: .cardWindow,
                        planChanged: result.isPlanChangedRefusal,
                        ownTerminal: ownTerminal))
                } else {
                    noteRefusal(card.id, verb: "board_dispatch", result: result)
                }
            }
            await client.refresh()
        }
    }

    /// The fields a Save sends, as the editor was seeded with them — the base
    /// of `mergedResend`. The card's stated fields (`STATED_FIELDS`) plus the
    /// few a Save also sends; a changed field outside the Mac's `current`
    /// makes the merge return nothing, and show-both runs as before.
    nonisolated static func seedFields(_ d: BoardDraft) -> [String: String] {
        ["title": d.title, "summary": d.summary, "prompt": d.prompt,
         "project": d.project, "root": d.root, "tool": d.tool,
         "model": d.model, "effort": d.effort, "priority": d.priority,
         "workflow": d.workflow, "area": d.area, "kind": d.kind]
    }

    /// A guarded Save the Mac refused as stale (`first`, with its `current`):
    /// when the person's changes and the other change touch different things
    /// (`CardSaveMerge`), resend **only the person's fields**, once, at the
    /// Mac's revision, as a new press, and count it (`card_save_merged`).
    /// Returns that second answer, or `nil` where nothing was resent (the
    /// caller shows both versions, as before). A second refusal is the
    /// caller's to draw as the stale refusal it is.
    func mergedResend(cardId: String, sent: [String: String],
                      first: OutcomeActionReply,
                      client: DaemonClient) async -> OutcomeActionReply? {
        guard first.isCardChangedRefusal || first.refusalCode == "stale",
              let theirs = first.currentFields,
              let theirRevision = Int(theirs["revision"] ?? ""),
              editing == cardId, !editor.seeded.isEmpty,
              RefusalRecovery.move(verb: "board_update", refusal: "stale",
                                   attempt: 0) == .autoRetryOnce else { return nil }
        var mine = sent
        mine["expected_revision"] = nil
        guard let fields = CardSaveMerge.resend(base: editor.seeded, mine: mine,
                                                theirs: theirs) else {
            PanelUsage.shared.saveMerged("collided")
            return nil
        }
        var body = fields
        body["expected_revision"] = String(theirRevision)
        let second = await client.outcomeWrite(
            action: "board_update", cardId: cardId, fields: body)
        if second.ok {
            PanelUsage.shared.saveMerged("merged")
            for (key, value) in theirs where key != "revision" { editor.seeded[key] = value }
            for (key, value) in fields { editor.seeded[key] = value }
        } else {
            PanelUsage.shared.saveMerged("refused_again")
        }
        return second
    }

    /// One refusal's reading (`RefusalRecovery.move`): an already-done one
    /// reads as done (no red line, the board refreshes after); a stale or busy
    /// one keeps its words and offers Retry; the rest show the words.
    func noteRefusal(_ cardId: String, verb: String, result: ActionResult,
                     press: CardVerb? = nil) {
        refusedVerbs[cardId] = press
            ?? (verb == "board_dispatch" ? .start
                : verb == "board_refine" ? .refine : nil)
        switch RefusalRecovery.move(verb: verb, refusal: result.refusalCode,
                                    attempt: 0) {
        case .readAsDone:
            refusals[cardId] = ""
            retryOffers[cardId] = nil
        case .offerRetry:
            refusals[cardId] = result.detail.isEmpty ? "Dark Army said no" : result.detail
            retryOffers[cardId] = RetryOffer(
                verb: verb, code: RefusalRecovery.code(result.refusalCode))
        case .autoRetryOnce, .confirm, .showReason:
            refusals[cardId] = result.detail.isEmpty ? "Dark Army said no" : result.detail
            retryOffers[cardId] = nil
        }
    }

    /// Retry under a refusal. Counted first. An armed verb (Start) arms its
    /// own confirmation, so the second press, which re-runs every Mac guard
    /// as a fresh press, is the person's; an unarmed one sends again.
    func retry(_ card: BoardCard, client: DaemonClient) {
        guard let offer = retryOffers[card.id] else { return }
        PanelUsage.shared.retryPressed(kind: offer.verb, refusal: offer.code)
        retryOffers[card.id] = nil
        refusals[card.id] = ""
        switch offer.verb {
        case "board_dispatch":
            arm(card.id)
        case "board_refine":
            refineCard(card, client: client)
        default:
            break
        }
    }

    /// Every Start press's one send: Start goes disabled the moment it is
    /// pressed and stays so until the daemon has answered and the board has
    /// been read again. A refusal takes it back at once; an acceptance
    /// leaves it to `reconcile`, against the snapshot read after the answer,
    /// so a card the daemon queued instead of launching shows QUEUED (and a
    /// disabled Start) rather than an enabled Start that looks unpressed.
    func dispatchStart(_ cardId: String, client: DaemonClient,
                       skipPlanGate: Bool = false,
                       ownTerminal: Bool = false,
                       send: (@MainActor () async -> ActionResult)? = nil) async -> ActionResult {
        refusals[cardId] = ""
        retryOffers[cardId] = nil
        starting.insert(cardId)
        startRequests.insert(cardId)
        let result: ActionResult
        if let send {
            result = await send()
        } else {
            result = await client.boardDispatch(
                cardId, skipPlanGate: skipPlanGate, ownTerminal: ownTerminal)
        }
        startRequests.remove(cardId)
        if result.ok && send != nil { return result }
        if result.ok {
            await client.refresh()
            reconcile(with: client.snapshot.board)
        } else {
            starting.remove(cardId)
        }
        return result
    }

    /// `startCard`'s optimism, `startCard`'s take-back: the spinner is
    /// reconciled against the snapshot's own `refineState`.
    func refineCard(_ card: BoardCard, client: DaemonClient) {
        refusals[card.id] = ""
        retryOffers[card.id] = nil
        refining.insert(card.id)
        Task { @MainActor in
            let result = await client.boardRefine(card.id)
            if !result.ok {
                refining.remove(card.id)
                noteRefusal(card.id, verb: "board_refine", result: result)
            }
            await client.refresh()
        }
    }

    // MARK: - Picking cards

    /// The chosen card, where it is on screen: a key never acts on a card
    /// the person cannot see.
    func chosenCard(in board: Board) -> BoardCard? {
        guard let id = pick.chosen, let card = board.cards.first(where: { $0.id == id }),
              shows(card) else { return nil }
        if let columns = columnsOnScreen?(), !columns.contains(where: { $0.cards.contains(id) }) {
            return nil
        }
        return card
    }

    /// Whether a click picks the card instead of opening it: ⌘ takes it or
    /// lets it go, ⇧ takes the run from the last one, and in a column with
    /// tick boxes any click ticks.
    func picks(_ id: String, _ keys: NSEvent.ModifierFlags) -> Bool {
        let column = columnsOnScreen?().first { $0.cards.contains(id) }
        if keys.contains(.shift) {
            pickRefusal = ""
            pick.run(to: id, in: column?.cards ?? [id])
            return true
        }
        guard keys.contains(.command) || (pick.column != nil && pick.column == column?.id)
        else { return false }
        pickRefusal = ""
        pick.toggle(id)
        return true
    }

    /// *Select* in a card's list: the card is ticked and its column draws
    /// tick boxes.
    func pickOne(_ card: BoardCard) {
        let column = columnsOnScreen?().first { $0.cards.contains(card.id) }
        select(in: column?.id ?? card.column, holding: Set(column?.cards ?? [card.id]))
        if !pick.ticked.contains(card.id) { pick.toggle(card.id) }
    }

    /// *Select…* in a column's list.
    func select(in column: String, holding cards: Set<String>) {
        pickRefusal = ""
        pick.select(in: column, holding: cards)
    }

    // MARK: - Review & merge, several cards

    nonisolated static let mergeAllPress = "board:merge_all:"

    /// *Review & merge N*: every card of the shown projects that is offered
    /// it, held with Undo. The press names its cards, so one that finishes
    /// during the wait never joins.
    func holdMergeAll(client: DaemonClient, presses: LookPresses = .shared,
                      send: (@MainActor (String) async -> ActionResult)? = nil) {
        let ids = ReviewMergeAll.ids(
            client.snapshot.board.cards.filter { showsProject($0.project) })
        guard !ids.isEmpty, mergeRun?.sending != true else { return }
        let press = Self.mergeAllPress + ids.sorted().joined(separator: ",")
        guard presses.current?.id != press else { return }
        disarm()
        presses.press(id: press,
                      words: ids.count == 1 ? CardVerbWords.held(.reviewMerge)
                          : RowSelection.Step.merge.held(ids.count),
                      counts: .merge) {
            LastSends.run { [weak self] in
                PanelUsage.shared.cardVerb(.reviewMergeAll, via: .row,
                                           column: BoardColumn.done.rawValue)
                await self?.reviewMergeAll(ids, client: client, send: send)
            }
        }
    }

    /// Sends `ids` one by one. Each card is read again before it goes; one
    /// that no longer fits is not sent and says so. A second run joins the
    /// result on screen.
    func reviewMergeAll(_ ids: [String], client: DaemonClient,
                        send: (@MainActor (String) async -> ActionResult)? = nil) async {
        func cards() -> [String: BoardCard] {
            Dictionary(client.snapshot.board.cards.map { ($0.id, $0) },
                       uniquingKeysWith: { a, _ in a })
        }
        let held = cards()
        let titles = Dictionary(ids.map { ($0, held[$0]?.title ?? "") },
                                uniquingKeysWith: { a, _ in a })
        if var run = mergeRun {
            let left = Set(run.ids.filter {
                held[$0]?.column == BoardColumn.done.rawValue && held[$0]?.mergeState != "merged"
            })
            run.ids = MergeRunRule.carried(run.ids, unmerged: left, new: ids)
            run.notes = MergeRunRule.without(run.notes, Set(ids))
            run.titles.merge(titles) { _, new in new }
            if run.sending {
                // The loop already running takes these too.
                run.batch += ids.filter { !run.batch.contains($0) }
                run.stopped = false
                mergeRun = run
                return
            }
            run.batch = ids
            run.sent = 0
            run.sending = true
            run.stopped = false
            mergeRun = run
        } else {
            mergeRun = BoardMergeRun(ids: ids, batch: ids, titles: titles)
        }
        while let run = mergeRun, !run.stopped, run.sent < run.batch.count {
            let id = run.batch[run.sent]
            if let card = cards()[id] {
                if !ReviewMergeAll.ids([card]).isEmpty {
                    refusals[id] = ""
                    let result: ActionResult
                    if let send { result = await send(id) } else { result = await client.boardReviewMerge(id) }
                    if result.ok {
                        mergeRun?.waiting[id] = Self.verbMark(card)
                    } else {
                        refusals[id] = result.detail
                        mergeRun?.notes[id] = result.detail
                    }
                } else if !ReviewMergeAll.busy(card), card.mergeState != "merged" {
                    mergeRun?.notes[id] = "It changed since the press, so it was not sent."
                }
            }
            mergeRun?.sent += 1
            noteMergeRun(client.snapshot.board)
        }
        mergeRun?.sending = false
        // A press nobody picks up is not at work for ever.
        let waiting = mergeRun?.waiting ?? [:]
        Task { @MainActor [weak self] in
            try? await Task.sleep(for: .seconds(Self.verbPressPatience))
            for (id, mark) in waiting where self?.mergeRun?.waiting[id] == mark {
                self?.mergeRun?.waiting[id] = nil
            }
        }
        if send == nil { await client.refresh() }
        noteMergeRun(client.snapshot.board)
    }

    /// The run against a new board (`BoardMergeRun.note`).
    func noteMergeRun(_ board: Board) {
        guard var run = mergeRun else { return }
        run.note(Dictionary(board.cards.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a }))
        if run != mergeRun { mergeRun = run }
    }

    /// **The rule, because we have now been bitten by it twice: every route
    /// back into a startable column clears the card's link.** `board_update`
    /// only ever writes the fields it is given, so a card moved into Backlog
    /// by a plain update keeps the `session_id` of the run that already
    /// happened — and `dispatch.guard` then refuses it forever with "this
    /// card is already being worked on". Back and Reopen had the identical
    /// bug, so the fix is here in the one function every column button goes
    /// through rather than at each call site. `BoardView.move(_:to:)` is the
    /// drag-and-drop half and follows the same rule off the same flag.
    ///
    /// `done` and `in_progress` stay a plain update — the link is exactly
    /// what they want to keep.
    func moveCard(_ card: BoardCard, to column: BoardColumn, client: DaemonClient) {
        // Held like a merge verb (`verbPressed`): the move changes the
        // card's column, which is its own pickup.
        let fields = ["column_name": column.rawValue]
        sendVerb(card, client: client) { [client, card] in
            column.clearsSessionLink
                ? await client.boardReset(card.id, fields: fields)
                : await client.boardUpdate(card.id, fields: fields)
        }
    }

    /// Show the card window's question. After `openEditor`, never before:
    /// that disarms.
    func askReopen(_ card: BoardCard) {
        disarm()
        reopenAsk = card.id
    }

    /// A finished card goes back to Backlog with whatever was typed; a card
    /// already out of Done just saves the words. The ask closes and the draft
    /// goes only when the daemon says yes.
    func sendChangeRequest(_ card: BoardCard, text: String,
                           client: DaemonClient) {
        let done = card.column == BoardColumn.done.rawValue
        let fields = done
            ? AnotherPass.moveFields(to: BoardColumn.backlog.rawValue,
                                     text: text, stored: card.changeRequest)
            : AnotherPass.fields(text: text, stored: card.changeRequest)
        let id = card.id
        if fields.isEmpty {
            closeReopenAsk(id)
            return
        }
        sendVerb(card, client: client) { [weak self, client] in
            let result = done
                ? await client.boardReset(id, fields: fields)
                : await client.boardUpdate(id, fields: fields)
            if result.ok {
                self?.closeReopenAsk(id)
                // Words alone move no verb mark, so let the buttons go now.
                if !done { self?.verbPressed[id] = nil }
            }
            return result
        }
    }

    private func closeReopenAsk(_ id: String) {
        reopenDrafts[id] = nil
        if reopenAsk == id { reopenAsk = nil }
    }

    func armClearDone(scope: BulkClearDoneScope, at place: ClearDonePlace = .heading) {
        disarm()
        clearDonePlace = place
        clearDoneGate = .asking(scope)
        clearDoneRefusal = ""
    }

    func beginClearDone(currentScope: BulkClearDoneScope)
        -> BulkClearDoneScope? {
        guard case .asking(let expected) = clearDoneGate,
              expected == currentScope else {
            noteDoneScopeChanged(currentScope)
            return nil
        }
        clearDoneGate = .requesting(expected)
        clearDoneRefusal = ""
        return expected
    }

    func finishClearDone(_ result: ActionResult, currentBoard: Board) {
        guard case .requesting(let expected) = clearDoneGate else { return }
        guard result.ok else {
            resetClearDoneGate()
            clearDoneRefusal = result.detail
            return
        }
        // A push can race ahead of HTTP 200. Enter the snapshot phase first,
        // then inspect the newest held board so that raced frame completes it.
        clearDoneGate = .awaitingSnapshot(expected)
        clearDoneRefusal = ""
        reconcileClearDone(with: currentBoard)
    }

    func cancelClearDone() {
        resetClearDoneGate()
        clearDoneRefusal = ""
    }

    func noteDoneScopeChanged(_ currentScope: BulkClearDoneScope) {
        switch clearDoneGate {
        case .asking(let expected):
            guard expected != currentScope else { return }
            resetClearDoneGate()
            clearDoneRefusal = "Done changed while you were asked. "
                + "Nothing was cleared; ask again for the new set."
        default:
            break
        }
    }

    private func resetClearDoneGate() {
        clearDoneGate = .idle
    }

    private func reconcileClearDone(with board: Board) {
        switch clearDoneGate {
        case .asking(let expected):
            noteDoneScopeChanged(expected.current(in: board))
        case .awaitingSnapshot(let expected):
            if expected.current(in: board) != expected {
                resetClearDoneGate()
                clearDoneRefusal = ""
            }
        case .idle, .requesting:
            break
        }
    }

    /// Title, summary, prompt — the three things a person searching the
    /// board is looking at. Case and diacritic insensitive.
    ///
    /// One phrase is not text at all: `#card <hex>` names exactly one card by
    /// id (`CardToken`). It **skips the text scan entirely**, so a card whose
    /// title happens to carry the literal phrase is not a match.
    func matches(_ card: BoardCard) -> Bool {
        if let tokens = CardToken.parseAll(query) {
            return tokens.contains { CardToken.matches(token: $0, cardId: card.id) }
        }
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !needle.isEmpty else { return true }
        if card.title.localizedStandardContains(needle) { return true }
        if card.summary.localizedStandardContains(needle) { return true }
        if card.prompt.localizedStandardContains(needle) { return true }
        return false
    }

    func noteHover(_ target: BoardDropTarget, row: BoardColumn? = nil, hovering: Bool) {
        drag.noteHover(target, row: row, hovering: hovering)
    }

    func takeDrop(fallback: BoardDropTarget) -> BoardDropTarget? {
        drag.takeDrop(fallback: fallback)
    }

    /// Open an existing card.
    ///
    /// `client` is passed in rather than held: `BoardState` is view state, and
    /// owning a reference to the network client would make every call site
    /// wonder which of the two is in charge of a fetch.
    /// `client` is **not** optional, and that is the
    /// point: a card whose prompt or summary arrived truncated cannot be
    /// saved until the real text is fetched, so a call site with no way to
    /// fetch it would open an editor whose Save is disabled forever with
    /// nothing on screen saying why. It used to default to nil for the
    /// composer's benefit; the composer has its own verb now, and this one
    /// cannot be called without the means to finish what it starts.
    func openEditor(_ card: BoardCard, client: DaemonClient) {
        // An in-flight create still names the current folder. Opening
        // another card would skip keep on a successful create, then
        // discard the copies the new card now owns.
        if composerSaving { return }
        // Opening another card takes the question with it.
        if cardAsk?.cardId != card.id { cardAsk = nil }
        noteEditorLeaving()
        // A composer displaced by an existing card used to leave its staging
        // to die at the next close. It banks instead — the fork lives inside
        // `bankComposerDraft()` so no route can pick wrong.
        bankComposerDraft()
        stopDraftAutosave()
        disarm()
        donePinned = nil
        prepareGeneration += 1
        editor.draft = BoardDraft(card)
        editor.seeded = Self.seedFields(editor.draft)
        editor.fetchedPrompt = nil
        editor.fetchedSummary = nil
        editing = card.id
        PanelAnalytics.track("card_window_opened", ["column": PanelUsageRules.column(card.column)])
        PanelUsage.shared.cardWindowOpened(column: card.column)
        if card.promptTruncated || card.summaryTruncated {
            fetchFullCard(card.id, client: client)
        }
    }

    /// Open the composer — the same sheet with no card behind it. Needs no
    /// client: there is nothing to fetch, because there is nothing there yet.
    func openComposer(defaultProject: String, defaultRoot: String,
                      offeredTools: [String], preferredTool: String = BoardDraft.preferredTool) {
        // An in-flight create still names the current folder. Minting a
        // new one would discard copies the daemon is about to record.
        if composerSaving { return }
        disarm()
        prepareGeneration += 1
        noteEditorLeaving()
        // A contentful composer displaced by a fresh New card banks rather
        // than burns; an empty one still discards its folder.
        bankComposerDraft()
        stagingId = CardAttachments.mintStagingId()
        editor.stagedAttachments = []
        refusals[BoardState.newCard] = ""
        editor.draft = BoardDraft()
        editor.seeded = [:]
        editor.fetchedPrompt = nil
        editor.fetchedSummary = nil
        PanelAnalytics.track("composer_opened")
        PanelUsage.shared.composerOpened(resumed: false)
        editor.draft.project = defaultProject
        editor.draft.root = defaultRoot
        // Pre-select Claude only where the daemon says it can start it. The
        // field's own default stays "" so `resumeDraft` and `init(_ card:)`
        // never inherit a choice nobody made. `model` stays "" from `init()`.
        editor.draft.tool = BoardDraft.defaultTool(offered: offeredTools, preferred: preferredTool)
        editing = BoardState.newCard
        startDraftAutosave()
    }

    /// Product analytics (`PanelUsage`): the editor on screen is about to
    /// be left or replaced. Before `bankComposerDraft()`, which decides what
    /// the composer's end was (kept or left). A card window's close, or a
    /// composer's end; the composer's clock stops a save's own
    /// `closeEditor()` from counting twice.
    private func noteEditorLeaving() {
        if editing == BoardState.newCard {
            PanelUsage.shared.composerClosed(kept: composerDraftRecord() != nil)
        } else if editing != nil {
            PanelUsage.shared.cardWindowClosed()
        }
    }

    /// Project a new card is filed under: the single tick if there is one;
    /// under several ticks, the old ladder (busiest live project, else first
    /// known name) restricted to the ticked set — a card filed under an
    /// unticked project would vanish from the board being looked at — with
    /// the first ticked name (sorted) as the floor; with nothing ticked,
    /// today's behaviour verbatim.
    func filingProject(board: Board, agents: Agents) -> String {
        if let single = singleProject { return single }
        if !projectFilter.isEmpty {
            if let live = agents.running.first(
                where: { showsProject($0.project) })?.project {
                return live
            }
            if let known = board.projectNames.first(
                where: { showsProject($0) }) {
                return known
            }
            return projectFilter.sorted().first ?? ""
        }
        if let last = PanelPlacement.composerRoot(),
           let hit = board.projects.first(where: { $0.root == last }) {
            return hit.name
        }
        return agents.running.first?.project
            ?? board.projectNames.first ?? ""
    }

    /// Folder Start would launch into, taken from the daemon's window list
    /// so the composer cannot offer a root the guard would refuse.
    func filingRoot(board: Board, agents: Agents) -> String {
        if projectFilter.isEmpty,
           let last = PanelPlacement.composerRoot(),
           board.projects.contains(where: { $0.root == last }) {
            return last
        }
        let want = filingProject(board: board, agents: agents)
        // Project `""` — the Other pile, a reachable filing answer now that
        // `Set([""])` is a real selection — has no root by definition.
        // Falling through to an arbitrary project's root seeded the composer
        // with project "" beside some named project's root, and the picker
        // (which reads the *root*) displayed a project a save would never
        // send. Unanswered is honest; mismatched is not.
        guard !want.isEmpty else { return "" }
        if let hit = board.projects.first(where: { $0.name == want }) {
            return hit.root
        }
        return board.cards.first(where: { $0.project == want && !$0.root.isEmpty })?
            .root ?? board.projects.first?.root ?? ""
    }

    func closeEditor() {
        // An in-flight create still names this folder. Closing would
        // discard copies the daemon is about to record, and would hide
        // the sheet that has to show a refusal.
        if composerSaving { return }
        // The card window's Start and Done arm the same slots the tile
        // reads (`armed`, `doneArmed`), so an arm left standing here would
        // outlive Escape / ⌘W / Close and leave the tile asking "Really
        // start?" for a press nobody can see any more.
        disarm()
        prepareGeneration += 1
        // Before `editing` is cleared: banking asks whether the composer is
        // the thing being closed. Six routes land here — Close, Escape, ⌘W,
        // the red button, `hide()`, `CardWindowController.close()` — and the
        // bank-or-discard fork lives inside `bankComposerDraft()` so not one
        // of them can pick wrong.
        noteEditorLeaving()
        bankComposerDraft()
        stopDraftAutosave()
        editing = nil
    }

    /// Throw away copies the composer made if the card was never saved.
    /// Save clears `stagingId` first so this is a no-op on success. The
    /// folder is discarded even when the staged list is still empty — a
    /// copy in flight has not listed its paths yet.
    func discardStagedAttachments() {
        let id = stagingId
        releaseStagingToDraft()
        guard !id.isEmpty else { return }
        Task.detached { CardAttachments.discard(id) }
    }

    /// `discardStagedAttachments`' bookkeeping **minus the folder removal**:
    /// the copies now belong to a draft row that names them, so deleting the
    /// folder here would throw away exactly the work being kept.
    func releaseStagingToDraft() {
        editor.stagedAttachments = []
        stagingId = ""
        editor.stagingInFlight = 0
        let waiters = stagingWaiters
        stagingWaiters.removeAll()
        waiters.forEach { $0.resume() }
    }

    // MARK: - Drafts

    func reloadDrafts() {
        drafts = CardDrafts.all()
    }

    nonisolated static let dropAllDraftsPress = "drafts:clear"
    nonisolated static func dropDraftPress(_ id: String) -> String { "draft:\(id)" }

    /// The drafts still there: one whose deletion waits for Undo is gone.
    func shownDrafts(held press: String?) -> [CardDraft] {
        guard let press else { return drafts }
        if press == Self.dropAllDraftsPress { return drafts.filter { $0.id == stagingId } }
        return drafts.filter { Self.dropDraftPress($0.id) != press }
    }

    /// Deletes one draft and its files, held with Undo. The one open in the
    /// composer is never deleted: its files are still on the form.
    func dropDraft(_ draft: CardDraft, presses: LookPresses = .shared) {
        let id = draft.id
        guard id != stagingId else { return }
        draftNotice = ""
        presses.press(id: Self.dropDraftPress(id), words: "Draft deleted", counts: .clear) {
            [weak self] in
            guard let self, id != self.stagingId else { return }
            CardDrafts.remove(id)
            Task.detached { CardAttachments.discard(id) }
            self.reloadDrafts()
        }
    }

    /// Deletes every draft but the open one, held with Undo, if there are
    /// still as many as were named.
    func dropAllDrafts(presses: LookPresses = .shared) {
        let count = drafts.filter { $0.id != stagingId }.count
        guard count > 0 else { return }
        draftNotice = ""
        presses.press(id: Self.dropAllDraftsPress,
                      words: count == 1 ? "Draft deleted" : "\(count) drafts deleted",
                      counts: .clear) { [weak self] in
            guard let self else { return }
            if let gone = CardDrafts.clearAll(expectedCount: count, excluding: self.stagingId) {
                for id in gone { Task.detached { CardAttachments.discard(id) } }
            } else {
                self.draftNotice = BoardDraftWords.changed
            }
            self.reloadDrafts()
        }
    }

    /// The record the open composer would be banked as, or nil when there is
    /// no composer, no identity, a create on the wire, or nothing worth
    /// keeping. **One predicate, three callers** — autosave, banking, and the
    /// tests — so the tick and the close can never disagree about what a
    /// draft is.
    private func composerDraftRecord() -> CardDraft? {
        guard editing == BoardState.newCard, !stagingId.isEmpty,
              !composerSaving,
              CardDrafts.worthKeeping(draft: editor.draft, staged: editor.stagedAttachments)
        else { return nil }
        return CardDraft(id: stagingId,
                         project: editor.draft.project,
                         root: editor.draft.root,
                         title: editor.draft.title,
                         summary: editor.draft.summary,
                         prompt: editor.draft.prompt,
                         workflow: editor.draft.workflow,
                         idea: editor.draft.idea,
                         tool: editor.draft.tool,
                         kind: editor.draft.kind,
                         model: editor.draft.model,
                         effort: editor.draft.effort,
                         attachments: editor.stagedAttachments,
                         updatedAt: Date().timeIntervalSince1970,
                         priority: editor.draft.priority,
                         area: editor.draft.area,
                         beneficiary: editor.draft.outcome.beneficiary,
                         intendedBenefit: editor.draft.outcome.intendedBenefit,
                         successCriterion: editor.draft.outcome.successCriterion,
                         expanded: editor.draft.expanded,
                         blockedBy: editor.draft.blockedBy)
    }

    /// The autosave tick. Writes the row and leaves the folder where it is —
    /// it never clears or discards anything, because deletion is only ever a
    /// person's verb or a successful create.
    func autosaveDraftIfNeeded() {
        guard let record = composerDraftRecord() else { return }
        CardDrafts.upsert(record)
        reloadDrafts()
    }

    /// Keep the open composer's work, or discard it — the fork the whole
    /// feature turns on, in one place. Contentful: write the row, then
    /// release the staging *without* removing the folder, because the row now
    /// names it. Otherwise fall through to today's behaviour exactly.
    func bankComposerDraft() {
        guard let record = composerDraftRecord() else {
            discardStagedAttachments()
            return
        }
        CardDrafts.upsert(record)
        releaseStagingToDraft()
        reloadDrafts()
    }

    /// Put a stored draft back on screen. Deliberately **no fresh
    /// `mintStagingId()`**: resuming reuses the draft's own folder, so
    /// autosave keeps overwriting one row instead of breeding a row per
    /// reopen, and the staged copies are already in place. A file deleted on
    /// disk since the draft was written drops off the list rather than riding
    /// as a phantom the save would record.
    func resumeDraft(_ d: CardDraft) {
        guard !composerSaving else { return }
        noteEditorLeaving()
        bankComposerDraft()
        disarm()
        prepareGeneration += 1
        stagingId = d.id
        editor.stagedAttachments = d.attachments.filter {
            CardAttachments.resolve($0) != nil
        }
        var next = BoardDraft()
        next.title = d.title
        next.summary = d.summary
        next.prompt = d.prompt
        next.project = d.project
        next.root = d.root
        next.tool = d.tool
        next.kind = d.kind
        next.model = d.model
        next.effort = d.effort
        next.workflow = d.workflow
        next.idea = d.idea
        next.outcome.beneficiary = d.beneficiary
        next.outcome.intendedBenefit = d.intendedBenefit
        next.outcome.successCriterion = d.successCriterion
        next.priority = d.priority
        next.area = d.area
        next.blockedBy = d.blockedBy
        next.expanded = d.expanded
        editor.draft = next
        editor.seeded = [:]
        editor.fetchedPrompt = nil
        editor.fetchedSummary = nil
        refusals[BoardState.newCard] = ""
        editing = BoardState.newCard
        startDraftAutosave()
        reloadDrafts()
        PanelUsage.shared.composerOpened(resumed: true)
    }

    private func startDraftAutosave() {
        stopDraftAutosave()
        autosaveTimer = Timer.scheduledTimer(
            withTimeInterval: CardDrafts.autosaveInterval,
            repeats: true) { [weak self] _ in
            Task { @MainActor in self?.autosaveDraftIfNeeded() }
        }
    }

    private func stopDraftAutosave() {
        autosaveTimer?.invalidate()
        autosaveTimer = nil
    }

    /// Keep the copies — the card now owns them. Call after create
    /// succeeds, before `closeEditor`. Does not discard the folder.
    /// In-flight copies must have finished first (`waitForStaging`),
    /// or `keepIfOwned` would see a cleared stagingId and unlink them.
    func keepStagedAttachments() {
        editor.stagedAttachments = []
        stagingId = ""
    }

    /// A drop or Attach started copying into `id`. No-op if this is no
    /// longer the open composer's folder — the copy is then a leftover
    /// `keepIfOwned` will unlink.
    func beginStaging(for id: String) {
        guard stagingId == id, !id.isEmpty else { return }
        editor.stagingInFlight += 1
    }

    /// One copy finished (accepted or refused). Ignored when `id` is not
    /// the current composer, so a late hop cannot hold or release the
    /// next New card's Save.
    func endStaging(for id: String) {
        guard stagingId == id else { return }
        guard editor.stagingInFlight > 0 else { return }
        editor.stagingInFlight -= 1
        guard editor.stagingInFlight == 0 else { return }
        let waiters = stagingWaiters
        stagingWaiters.removeAll()
        waiters.forEach { $0.resume() }
    }

    /// Join every in-flight copy for this composer. Returns immediately
    /// when none are outstanding. Discarding the composer resumes this
    /// too, so a closed sheet cannot leave Prepare parked.
    func waitForStaging() async {
        await withCheckedContinuation { continuation in
            if editor.stagingInFlight == 0 {
                continuation.resume()
            } else {
                stagingWaiters.append(continuation)
            }
        }
    }

    var composerExpanded: Bool {
        ComposerPhase.expanded(flag: editor.draft.expanded, fields: [
            editor.draft.title, editor.draft.summary, editor.draft.prompt, editor.draft.workflow,
            editor.draft.outcome.beneficiary, editor.draft.outcome.intendedBenefit,
            editor.draft.outcome.successCriterion, editor.draft.priority, editor.draft.model,
            editor.draft.effort, editor.draft.area, editor.draft.blockedBy])
    }
    func revealPhaseTwo() { editor.draft.expanded = true }

    /// Why Save is held, in the words the sheet draws beside the button, or
    /// `nil` when nothing holds it. The single source: `saveHeld` is this
    /// function's boolean view, so a term added to one is a term added to
    /// both and the sentence can never disagree with the gate.
    ///
    /// The order is a decision, not the accident of an `||` chain.
    /// `composerSaving` leads because the press already happened and that is
    /// the most current fact (it cannot co-occur with a blank title — a save
    /// only starts from a titled draft). The human-actionable missing-title
    /// term comes next, so it wins over any transient term beside it: an
    /// empty title and a file still copying genuinely co-occur when something
    /// is dropped onto an unnamed composer, and naming the copy there tells
    /// the person to wait for something that will not unhold the button. The
    /// four transient terms follow, in the order they resolve themselves.
    func saveHoldReason(preparing: Bool) -> String? {
        if outcomeSaving { return "Saving the outcome…" }
        if composerSaving { return "Adding the card…" }
        if editing == BoardState.newCard, !composerExpanded {
            return ComposerPhase.holdReason
        }
        if editor.draft.title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return "Name it first"
        }
        if editor.draft.promptTruncated { return "Waiting for the full instructions" }
        if editor.draft.summaryTruncated { return "Waiting for the full description" }
        if preparing { return "Dark Army is still writing the instructions" }
        if editor.stagingInFlight > 0 { return "Still copying files" }
        return nil
    }

    /// Save is held while the title is empty, the prompt or summary is a
    /// truncated preview, Prepare is writing, a dropped file is still copying,
    /// or a composer create is on the wire. `preparing` stays a view flag
    /// because a finished Prepare must not unhold a truncated prompt.
    /// The terms themselves live in `saveHoldReason`; this is the boolean
    /// view of it.
    func saveHeld(preparing: Bool) -> Bool {
        saveHoldReason(preparing: preparing) != nil
    }

    /// Composer create finished. Success forgets the staging id (the
    /// card now owns the folder) and closes; a refusal keeps the
    /// composer open with the same folder and list, and writes the
    /// daemon's sentence where the sheet draws it.
    ///
    /// `stillComposer` is false when the sheet moved off `__new__`
    /// while the request was in flight. Success still keeps the
    /// folder — the card owns it — but must not close whatever is
    /// open now, and a refusal must not paint the new sheet.
    func finishComposerCreate(ok: Bool, detail: String,
                              stillComposer: Bool = true) {
        composerSaving = false
        if ok {
            PanelUsage.shared.composerSaved()
            // **Before** `keepStagedAttachments()` clears `stagingId`, or the
            // row survives its own card. The row only — the card owns the
            // folder now. And because the id is then empty, the `closeEditor`
            // below finds no composer identity and banks nothing: the
            // ordering is self-enforcing rather than commented into place.
            CardDrafts.remove(stagingId)
            stopDraftAutosave()
            keepStagedAttachments()
            reloadDrafts()
            if !editor.draft.root.isEmpty {
                PanelPlacement.saveComposerRoot(editor.draft.root)
            }
            if stillComposer {
                closeEditor()
            }
        } else if stillComposer {
            PanelUsage.shared.composerSaveRefused()
            refusals[BoardState.newCard] = detail
        }
    }

    /// Drop one staged copy from the composer. No-op while create is
    /// on the wire: the request already snapshotted the list.
    func unstageAttachment(_ rel: String) {
        guard !composerSaving else { return }
        editor.stagedAttachments.removeAll { $0 == rel }
        if let path = CardAttachments.resolve(rel) {
            try? FileManager.default.removeItem(atPath: path)
        }
    }

    /// Fill the draft with the card's real instructions and description.
    ///
    /// Writes only a field whose truncated flag is still set: that editor is
    /// disabled, but its sibling is live, and overwriting both would drop
    /// keystrokes made while the GET was in flight. Guarded on the editor
    /// still being open *and still on the same card*: a sheet closed and
    /// reopened on a different card while this was in flight would otherwise
    /// have one card's prompt dropped into another's draft, and the person
    /// would save it without ever seeing the swap. A failed fetch leaves the
    /// truncated flags set, which leaves Save disabled — refusing to write
    /// is the right way to fail here.
    private func fetchFullCard(_ cardId: String, client: DaemonClient) {
        Task { @MainActor in
            guard let full = await client.boardCard(cardId) else { return }
            guard editing == cardId else { return }
            applyFetchedCard(full)
        }
    }

    /// Apply a fetched full row onto the draft. Internal so the sibling-
    /// overwrite rule can be pinned without a live daemon.
    func applyFetchedCard(_ full: BoardCard) {
        // The full read is a later copy of the same card, so the number the
        // Save guards against moves with the text it seeded.
        editor.draft.revision = full.revision
        editor.fetchedPrompt = full.prompt
        editor.fetchedSummary = full.summary
        if editor.draft.promptTruncated {
            editor.draft.prompt = full.prompt
            editor.draft.promptTruncated = false
            if editor.seeded["prompt"] != nil { editor.seeded["prompt"] = full.prompt }
        }
        if editor.draft.summaryTruncated {
            editor.draft.summary = full.summary
            editor.draft.summaryTruncated = false
            if editor.seeded["summary"] != nil { editor.seeded["summary"] = full.summary }
        }
    }

    /// The draft the open card was opened with — `BoardDraft(live)`, except
    /// that a field the snapshot sends truncated reads as the full text
    /// fetched for it, once that fetch has landed. The one baseline for
    /// "what is unsaved" and for Discard.
    func openedDraft(for live: BoardCard) -> BoardDraft {
        var opened = BoardDraft(live)
        if live.promptTruncated, let full = editor.fetchedPrompt {
            opened.prompt = full
            opened.promptTruncated = false
        }
        if live.summaryTruncated, let full = editor.fetchedSummary {
            opened.summary = full
            opened.summaryTruncated = false
        }
        return opened
    }

    /// Drop a card out of `starting` once the fleet agrees it is live — or once
    /// the daemon has given up on it and sent the card back to Backlog.
    func reconcile(with board: Board) {
        reconcileClearDone(with: board)
        settleQueue(with: board)
        if !starting.isEmpty {
            // Preparing the card's folder is part of starting it: clearing
            // there re-enabled Start for the seconds the folder took, and
            // then the card jumped to In progress.
            let stillWaiting = Set(board.cards.filter {
                $0.isDispatching || $0.isPreparingFolder
            }.map(\.id))
            starting.formIntersection(stillWaiting.union(startRequests))
        }
        // A card the board no longer lists is gone: that is the snapshot
        // agreeing, and the spinner has nothing left to wait for. A delete the
        // daemon refused clears at the call site instead, with its reason.
        if !deleting.isEmpty {
            deleting.formIntersection(Set(board.cards.map(\.id)))
        }
        // `starting`'s rule for the refinement: held until the snapshot
        // itself carries a refine state (the daemon publishes the board
        // before answering the HTTP call, so the frame this reconciles
        // against already has it), or until the card is gone.
        if !refining.isEmpty {
            let stillRefining = Set(board.cards.filter(\.isRefining).map(\.id))
            refining.formIntersection(stillRefining)
        }
        // A merge verb is picked up once the card's merge facts move (or the
        // card is gone); until then its buttons stay disabled.
        if !verbPressed.isEmpty {
            let byId = Dictionary(board.cards.map { ($0.id, $0) },
                                  uniquingKeysWith: { a, _ in a })
            let kept = verbPressed.filter { id, press in
                guard let card = byId[id] else { return false }
                return Self.verbMark(card) == press.mark
            }
            if kept.count != verbPressed.count { verbPressed = kept }
        }
        // A card that left the board leaves the choice and the quick look.
        var kept = pick
        kept.keep(Set(board.cards.map(\.id)))
        if kept != pick { pick = kept }
        if let id = look, !board.cards.contains(where: { $0.id == id }) { look = nil }
    }
}

/// The fields of the card editor, kept apart from `BoardCard` because a draft is
/// text somebody is still typing and a card is what the daemon holds.
struct BoardDraft {
    var outcome = OutcomeObjective()
    var outcomeRevision = 0
    /// The card's change number as it was when this draft was opened — the
    /// value Save guards against. `outcomeRevision`'s ring one step out: a
    /// number the store owns, carried on the draft so a Save is judged
    /// against the copy the person actually read.
    var revision = 0
    var outcomeLoaded = false
    /// The objective exactly as the last load put it in the boxes, so a
    /// newer report can tell "untouched" from "edited" without a flag per
    /// keystroke.
    var outcomeAsLoaded = OutcomeObjective()
    var confirmOutcomeScopeChange = false

    /// What a Save says about the objective, and it is nothing unless the
    /// objective was actually loaded into this draft. `outcomeLoaded` is
    /// set only by `OutcomeEditor`'s fetch, and that view mounts only once
    /// the "Benefit and success" fold is opened — so on a card saved with
    /// the fold closed the draft still holds `OutcomeObjective()`'s empty
    /// defaults, which are not the card's objective and must not be sent
    /// as it. The daemon runs its objective guard only when one of these
    /// keys is named (`_objective_guard`), so an empty answer here is a
    /// save of the card's own fields and nothing else.
    func objectiveFields() -> [String: String] {
        guard outcomeLoaded else { return [:] }
        var fields = outcome.fields
        fields["expected_outcome_revision"] = String(outcomeRevision)
        fields["confirm_outcome_scope_change"] = String(confirmOutcomeScopeChange)
        return fields
    }
    /// The assistant a fresh composer opens with.
    static let preferredTool = "claude"

    /// The composer's starting assistant, gated on the daemon's own offered
    /// list (`Board.tools`): with dispatch off, or from an older daemon, that
    /// list is empty and pre-selecting a name it lacks would put the word
    /// `Picker`'s selection outside its rows — a form claiming an assistant
    /// Dark Army cannot start. `""` there means "Nobody yet", exactly as before.
    static func defaultTool(offered: [String], preferred: String = preferredTool) -> String {
        if offered.contains(preferred) { return preferred }
        return offered.contains(preferredTool) ? preferredTool : ""
    }

    var title = ""
    var summary = ""
    var prompt = ""
    var project = ""
    var root = ""
    var tool = ""
    /// The card's kind. `""` is a build card; `"scout"` is an investigation.
    /// Chosen at creation and editable in Prep. Not counted by `worthKeeping`
    /// — like `tool`, a pick alone is seed state.
    var kind = ""
    /// Which model the assistant runs on, `""` meaning Default. Reset to `""`
    /// whenever `tool` changes (see `BoardCardSheet`), the view-side mirror of
    /// the store's own clear-on-retool — so a model from the wrong provider
    /// can never be left behind on a draft.
    var model = ""
    /// The reasoning effort, `""` meaning Default. Reset to `""` whenever the
    /// tool changes or the model's list no longer offers it (see
    /// `BoardCardSheet`) — the draft-side mirror of the store's own clears.
    var effort = ""
    /// How important this card is, `"0"`..`"100"`, or `""` for "no opinion".
    /// A string rather than an `Int?` all the way to the wire: the store's
    /// column is TEXT, and `_board_fields` turns a JSON integer `0` into
    /// `""` — so a number box that sent `0` would silently clear the score.
    /// Carried in a banked composer draft like the other typed fields: the
    /// composer draws the box, so a person can type the number before the
    /// card exists, and closing the form must not throw it away.
    var priority = ""
    var area = ""
    var column = BoardColumn.prep.rawValue
    /// The specialists this card expects, as the person typed them — one per
    /// line or comma-separated, normalised by the store.
    var workflow = ""
    /// The whole thought, in one box, that Prepare writes the other four
    /// fields from. **Composer scratch**: `init(_ card:)` deliberately does
    /// not set it, because a card has no idea field — it is never saved, and
    /// lives only here and in `card-drafts.json`.
    var idea = ""
    /// Whether the composer has opened its second half. False on a fresh
    /// composer; true in `init(_ card:)` so a saved card's editor is never
    /// gated.
    var expanded = false
    /// "Start the work by itself the moment the plan lands", ticked before the
    /// card exists. Rides `boardCreate`; on a saved card the toggle is
    /// immediate and this is not consulted. Deliberately **not** carried in a
    /// banked draft — `refine`'s stated rule, for the same reason: a banked
    /// draft carries no intent about starting anything.
    var startWhenPlanned = false
    /// Newline-separated card ids this draft waits on. The composer sends it
    /// with the create (`boardCreate(blockedBy:)`), Prepare fills it only
    /// while it is empty (`DependencySuggestion`), and a project-picker move
    /// clears it — the choices were that project's. Saving an existing card
    /// does not send it: the card window's WAITS ON section writes it.
    var blockedBy = ""
    /// Newline-joined relative attachment paths, filled from the card on
    /// an existing-card open. The composer writes `stagedAttachments`
    /// instead; this is the read-only half.
    var attachments = ""
    /// True while `prompt` here is only the preview the snapshot carried.
    ///
    /// The editor must not save in this state: the whole card's instructions
    /// would be replaced by their first 400 characters, silently, with no undo
    /// — the single most destructive thing in this change, which is why the
    /// flag is stated by the daemon rather than guessed from a length here.
    var promptTruncated = false
    /// Same contract as `promptTruncated` for the plain-words description.
    var summaryTruncated = false

    init() {}

    init(_ card: BoardCard) {
        outcomeRevision = card.outcomeRevision
        revision = card.revision
        title = card.title
        summary = card.summary
        prompt = card.prompt
        project = card.project
        root = card.root
        tool = card.tool
        kind = card.kind
        model = card.model
        effort = card.effort
        priority = card.priority
        area = card.area
        blockedBy = card.blockedBy
        column = card.column
        workflow = card.workflow.joined(separator: "\n")
        attachments = card.attachments.joined(separator: "\n")
        promptTruncated = card.promptTruncated
        summaryTruncated = card.summaryTruncated
        expanded = true
    }
}

/// One ask to show a card on the board. Equatable so `.onChange` can watch
/// it; the sequence number is what makes a repeat press a change.
struct CardRevealRequest: Equatable {
    let id: String
    let seq: Int
}

/// One ask to narrow the board to several cards (a WAITS mark's press).
struct CardFilterRequest: Equatable {
    let ids: [String]
    let seq: Int
}
