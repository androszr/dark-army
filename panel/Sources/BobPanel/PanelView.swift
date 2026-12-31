import AppKit
import Combine
import SwiftUI

struct PanelView: View {
    @ObservedObject var client: DaemonClient
    /// Key presses, read by a monitor on the AppKit side. Defaulted so a preview
    /// or a test can build the view without one.
    @ObservedObject var keys: KeyRouter = KeyRouter()
    /// "Show me this session" from outside the panel — today, a tap on a
    /// notification banner. Defaulted for the same reason `keys` is.
    @ObservedObject var focus: FocusRouter = FocusRouter()
    /// The board lives in this window, as the pane left of the fleet rail.
    /// Owned by the app delegate rather than here (`@ObservedObject`, not
    /// `@StateObject`): the card composer is its own window now, and
    /// `main.swift` has to reach the same instance to close it when the panel
    /// goes away. Constructed **exactly once** in the delegate — a default
    /// argument here would mint a new one per view rebuild and wipe the draft.
    let board: BoardState
    /// What the window reads of `board`: the caret's whereabouts, the
    /// project choice and density. Observed in place of the whole
    /// `BoardState`, whose every search keystroke and drag hover would
    /// redraw this view (`BoardPanelMirror`).
    @ObservedObject private var boardMirror: BoardPanelMirror
    /// Where the window is (`WindowNav`): the one owner of the place, the
    /// opened agent, back and forward. Every place flag below reads it.
    @ObservedObject var nav: WindowNav

    @MainActor
    init(client: DaemonClient, keys: KeyRouter? = nil,
         focus: FocusRouter? = nil, board: BoardState, nav: WindowNav? = nil,
         library: LibraryState? = nil, autopilot: AutopilotPageState? = nil) {
        if let library { _library = State(initialValue: library) }
        if let autopilot { _autopilot = State(initialValue: autopilot) }
        self.nav = nav ?? WindowNav()
        self.client = client
        self.keys = keys ?? KeyRouter()
        self.focus = focus ?? FocusRouter()
        self.board = board
        _boardMirror = ObservedObject(wrappedValue: board.panelMirror)
        _dismissals = StateObject(wrappedValue: NeedsYouDismiss { key, kind, fp in
            await client.inboxAck(key: key, kind: kind, fingerprint: fp)
        })
    }

    /// Dismiss on Needs you: the held presses and Dismiss all's question.
    @StateObject private var dismissals: NeedsYouDismiss

    /// Which view the panel is showing. A segmented head reusing the same frame
    /// and the same row furniture — a 50-row table does not justify a second
    /// window, and a second window is precisely what this project deleted.
    enum Tab: String, CaseIterable {
        /// First and default: what is waiting on you is the reason the panel
        /// gets opened, so it is what the panel opens on.
        case inbox = "Inbox"
        case agents = "Agents"
        /// The factory's org chart (`FleetMapPane`): you, the Chief Agent,
        /// Lead and Support Agents, the board strip, the selected project's
        /// card agents and the stations along the bottom. Its own tab since 30 Nov 2026 — Agents is the
        /// table alone, with no Table | Map switch.
        case map = "Map"
        /// The questions delegates put to the Chief Agent that wait on the
        /// person (`mission.chief_asks`), each answered with a press.
        case chief = "Chief"
        /// The desk-only report over `history.db`. Back on 20 Sep 2026 after
        /// a same-day removal; the phone never had it and still does not.
        case history = "History"
        /// The Library: plans and scout reports in the wide pane, the plans
        /// that wait on top (`LibraryView`).
        case reports = "Reports"
        /// Every goal Autopilot ran or runs, and the chosen one's steps,
        /// what needs the person, what went wrong and the pilots' lessons
        /// (`AutopilotPane`).
        case autopilot = "Autopilot"
        /// Add an article link, then each scouted page's ranked ideas: tick
        /// them to turn into planned cards, or to delete (`ScoutingPane`).
        case scouting = "Scouting"

        /// The tabs drawn on the strip itself. Reports and History are whole
        /// pages opened now and then, so they are chips
        /// on the window's top bar instead (`tucked`, `BrandBar`) — still one
        /// press and ⌃Tab away, never removed. Comm is no tab: talking to
        /// Lead Agents is its own group in the Terminals view
        /// (`TerminalsPane`, `CommRail`).
        static let primary: [Tab] = [.inbox, .agents, .map, .chief]

        /// The tabs that list the fleet — the table and the map share the
        /// project tabs, the selection and the detail pane.
        var showsFleet: Bool { self == .agents || self == .map }
        static let tucked: [Tab] = [.reports, .autopilot, .history, .scouting]
    }

    /// The value under which a selected row's detail may fill the content
    /// (`Tab.showsFleet`): the tables left the right side, so it never moves.
    private var tab: Tab { .agents }
    /// The page on show (`Tab.tucked`), or nil: read from the place.
    private var page: Tab? {
        RailLayout.page(for: nav.spot.place)
    }
    private var dashboardOpen: Bool {
        nav.spot.place == .dashboard && nav.spot.agent == nil
    }
    /// The grouped shortcut sheet, opened by the brand bar's **?** button
    /// or the `?` key (`ShortcutSheet`, drawn from `TriageLegend.groups`).
    @State private var keysLegendShown = false
    /// The ⌘K command palette (`CommandPaletteView`), and the action its
    /// choice left to run once the sheet has gone — a verb that opens
    /// another sheet cannot present over one still leaving.
    @State private var paletteShown = false
    @State private var palettePending: CommandPalette.Action?
    /// The Chief Agent column's dragged width (`FleetRailLayout`).
    @State private var railWidth: CGFloat = FleetRailLayout.stored()
    /// The window limits crossed (`WindowLayout.bands`).
    @State private var bands = WindowLayout.Bands(overlayColumn: false, foldSidebar: false)
    /// The list under the toolbar's coral label.
    @State private var needsShown = false
    /// The wide pane is wide enough for the Board and an agent together.
    @State private var boardFits = false
    @State private var agentPaneWidth = PanelPlacement.agentPaneWidth()
    @State private var besideMeasure = BoardBesideMeasure()
    /// The waiting entry ⌘J last opened.
    @State private var lastJumped = ""
    /// Steps to put the caret in the toolbar's search field.
    @State private var searchRequest = 0
    /// Where the caret was when Find anything opened.
    @State private var paletteReturn = CaretReturn()
    /// The Lead conversation last chosen, for Back to the Leads place.
    @State private var lastLeadTab = ""
    /// The views on the Terminals frame: the Terminals place and the three
    /// agent places.
    private var terminalsOpen: Bool { nav.spot.place.isTerminalPlace }
    /// The session the Terminals view shows (`TerminalsScope` resolves it).
    @State private var terminalsSession: String?
    /// A terminal asked for with New terminal, until its row comes.
    @State private var adhocArrival: AdhocArrival?
    /// The terminals that stand in windows of their own.
    @ObservedObject private var terminalWindows = TerminalWindows.shared
    /// The toolbar's Git button on Terminals (`ProjectGitPane`).
    @State private var terminalsShowGit = false
    /// The Terminals view's **Lead Agents** group: an agent place is showing
    /// Dark Army's own conversations instead of the projects' sessions.
    private var terminalsMission: Bool { WindowPlace.agents.contains(nav.spot.place) }
    /// Where each agent's page was left. A reference held, **not
    /// observed**: a tab press redraws the pane that observes it, never this
    /// view. Panel memory only, pruned with the snapshot (`DetailMemory`).
    @State private var detailMemory = DetailMemory()
    /// Reduce Motion, read once here and handed to every `Motion` call.
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// History's own lenses. They do not refetch: the report is already
    /// in hand, and the fold reads it again.
    /// History's lens, person, day and run. A plain `@State` reference this
    /// view does not observe: a day click redraws the History page, not the
    /// panel (`plans/2026-12-05-history-speed.md`, C). The Escape rungs follow
    /// `day` and `run` through `onReceive` below.
    @State private var history = HistoryPageState()
    /// The Library's source, choices, search and reads: a plain `@State`
    /// reference this view does not observe — a keystroke or an arrow redraws
    /// the page and the toolbar's line, not the panel
    /// (`plans/2026-12-05-panel-redraw-speed.md`, item 1).
    @State private var library = LibraryState()
    /// The Autopilot page's list, chosen goal and the pilots' lessons.
    @State private var autopilot = AutopilotPageState()
    /// The Scouting page's list, ticks and add field, and its Refresh.
    @State private var scouting = ScoutingPageState()
    @State private var scoutOpening = false
    /// The project tab the overview is showing. Keyed by the `ProjectTab`
    /// itself (a name) rather than by index, so a vanished
    /// neighbour cannot slide the highlight onto someone else.
    @State private var selectedTab: ProjectTab?
    /// The project whose full row list is open below the
    /// band. `nil` is the overview grid. Set synchronously with
    /// `keys.drilledIn` so Escape cannot hide the panel a beat before the
    /// flag lands.
    @State private var drilled: DrillTarget?
    /// Whether the project tabs + card grid are rolled down. Starts hidden
    /// whenever anyone needs you — that band is why the panel was opened, and
    /// the grid stole its height. Always shown when the band is empty, because
    /// then it is the only content. Selecting a waiter must not undo an
    /// open Projects shelf.
    @State private var showProjects = false
    @State private var expanded: String?
    /// Which rows are showing their agent's last words in full.
    ///
    /// Up here rather than as `@State` on the row, and that is a layout fact
    /// rather than a taste one: a `LazyVStack` with pinned section headers
    /// caches the height it measured for a row and does not re-measure it when
    /// state *inside* the row changes it. The chevron grew the text, the row
    /// kept its old height, and the extra lines painted straight over the
    /// section below. Toggling from here re-evaluates the stack's own body, so
    /// the row is measured again — which is why `expanded`, which has always
    /// lived here, never had the bug.
    @State private var fullText: Set<String> = []
    /// Which rows are on their way *down* the ladder.
    ///
    /// The rungs are closed → detail → message, and a row sitting at "detail,
    /// message folded" is two different states depending on how it got there:
    /// on the way up the next click opens the message, on the way down it
    /// closes the row. Without this the descent could not exist — folding the
    /// message would land on the rung whose click unfolds it again, and the row
    /// would never close. A row enters the set when its message is folded and
    /// leaves it whenever it is unfolded or the row is opened afresh, so the
    /// memo is only ever one click old.
    @State private var folding: Set<String> = []
    /// Which rows the dwell is still holding in the attention section — a
    /// **membership set, not a clock**. See `inAttention` for why leaving is
    /// delayed and arriving is not, and `stamps` for why the times are kept
    /// somewhere the view cannot see.
    @State private var attentionHold: Set<String> = []
    /// When each row was last seen needing a human.
    ///
    /// A reference box rather than `@State`, and that is the whole point:
    /// mutating it does not invalidate the view. It used to be the state itself,
    /// keyed by row and stamped with `Date()` — so **every** snapshot re-stamped
    /// every attention row with a new instant, the dictionary compared unequal,
    /// and `withAnimation { attentionHold = next }` relaid the entire list
    /// several times a second for as long as anything sat in *Needs you*. That
    /// is the same relayout-under-the-pointer that `api_server._broadcast`
    /// exists to throttle one layer down, reintroduced by the fix for it: a
    /// mouse-down and the mouse-up 100ms later must hit-test to the same view,
    /// and rows in that section did not survive the wait. What actually drives
    /// the drawing is which ids are held, which changes only when a row arrives
    /// or the dwell lets one go.
    private final class HoldStamps { var seen: [String: Date] = [:] }
    @State private var stamps = HoldStamps()
    /// Whether a sweep of `attentionHold` is already pending, so a burst of
    /// pushes schedules one rather than one each.
    @State private var sweepScheduled = false
    /// Which sections are rolled up. Seeded from `startsCollapsed` and then
    /// owned by the user. Held in memory rather than on disk deliberately: the
    /// panel process is launched once by the menu bar and driven over stdin, so
    /// it outlives every open and close — the state already survives everything
    /// except an app restart, and a preferences file for it would be machinery
    /// bought for that one case.
    /// Keyed by section rather than by category now that projects are the
    /// headings. A project that empties and comes back returns rolled down,
    /// which is the same amnesia a category section has always had.
    @State private var collapsed: Set<PanelSection> =
        Set(Category.allCases.filter(\.startsCollapsed).map(PanelSection.category))

    /// The row the keyboard is on. `nil` until someone presses a key — a panel
    /// that opens with a row already highlighted invites a press of Return that
    /// nobody aimed.
    private var selected: String? {
        get { nav.spot.agent }
        nonmutating set {
            guard let id = newValue else {
                nav.closeAgent()
                return
            }
            pick(id)
        }
    }

    /// `chat` asks for the agent's page even over the Terminals view.
    private func pick(_ id: String, chat: Bool = false) {
        nav.openAgent(id, on: Self.placeForAgent(
            from: nav.spot.place,
            hosted: scopedTerminalEntries.contains { $0.sessionId == id }, chat: chat))
    }
    /// The row a focus request put the selection on, and the sequence number of
    /// the request that did it. The id is what stops `selectTopAttentionIfNeeded`
    /// taking the selection straight back off a grid row we were *asked* to show
    /// — the two land in the same update when a banner opens a hidden panel. The
    /// seq is what makes applying idempotent, so the two deliverers can both call
    /// `syncFocus` and only the first one acts.
    @State private var focusedRow: String?
    @State private var appliedFocus = 0
    /// A card was just revealed on the board (`showCard(card:)`), so the
    /// board must stay up until a person acts.
    /// `selectTopAttentionIfNeeded` honours it without consuming it: on a
    /// hidden panel `client.visible` flips before `focus.shown`, so the
    /// reveal runs *before* the open's aim, and
    /// the aim that follows — and the one the next snapshot carries
    /// (`aimPendingSinceShown`) — would otherwise draw the top waiter's
    /// detail over the card. Spent with the pending aim, and cleared by
    /// `deselect()`, a row click, a focus request landing (`show(_:)`) and
    /// the panel leaving the screen — every one of them a person acting.
    @State private var revealedForCard = false
    /// A deliberate open aimed the selection against a snapshot that may be
    /// frozen (`hide()` stops the SSE client). Set on `focus.shown`, spent by
    /// the next snapshot through `RailLayout.aimAfterSnapshot`; `deselect()`,
    /// a row click and a hidden panel cancel it, so a closed detail stays
    /// closed.
    @State private var aimPendingSinceShown = false
    /// The first-run checklist's per-opening state (`FirstRunChecklist`):
    /// decided on the first authoritative snapshot after the panel appears,
    /// advanced by every snapshot, reset when it appears again.
    @State private var onboarding = FirstRunChecklist.Opening()
    /// The remembered completion, read once from `panel-position.json` and
    /// written back the moment it becomes true.
    @State private var checklistCompleted = PanelPlacement.checklistCompleted()
    /// The first-press question (`FirstVisitGate`).
    @ObservedObject private var firstVisit = FirstVisitGate.shared
    @State private var quietShown: QuietLaunch?
    /// The checklist's Enrol press: in flight, and the daemon's last refusal.
    @State private var checklistEnrolling = false
    @State private var checklistEnrolError = ""
    @State private var checklistEnrolNote = ""
    /// The Agents rail's filter line, in its own state object: typing redraws
    /// the rail's shell (`AgentFilterRail`), not this view
    /// (`plans/2026-12-05-panel-redraw-speed.md`, item 5).
    @State private var agentFilter = AgentFilterState()
    /// The filter as it stood after the last typing pause: the one write
    /// that redraws the window, so the detail pane follows the rail.
    @State private var filterSettled = ""
    private var filter: String {
        get { agentFilter.text }
        nonmutating set { agentFilter.text = newValue }
    }
    private var filterBinding: Binding<String> {
        Binding(get: { agentFilter.text }, set: { agentFilter.text = $0 })
    }
    /// The fleet fold, kept between frames (`FleetFoldCache`).
    @State private var fleetFolds = FleetFoldCache()
    @State private var sessionCardCache = SessionCardCache()
    /// The New terminal sheet, and the two fields it is filling in. View state
    /// only: an assistant started this way has no card, so there is nothing
    /// to bank and nothing to remember once the sheet closes.
    @State private var adhocSheetShown = false
    @State private var adhocRoot = ""
    @State private var adhocTool = ""
    /// The local choice picked in the sheet's "Run on" row, `""` for Claude's
    /// own servers (`docs/local-model.md`).
    @State private var adhocLocalModel = ""
    /// The daemon's own refusal, held until the next press so the sheet can
    /// draw it verbatim.
    @State private var adhocRefusal = ""
    @State private var adhocWorking = false
    @FocusState private var filterFocused: Bool
    /// An open agent's field is a second claimant on Space. OR'd into
    /// `keys.editing` with the filter so a focused field never also unfolds.
    @State private var stripEditing = false
    /// Held so the key handler can bring a selection into view. The proxy only
    /// exists inside `ScrollViewReader`'s builder, and the handler does not.
    @State private var scroller: ScrollViewProxy?

    /// The row verbs and their arm-then-confirm gate, shared by mouse and
    /// keyboard. See `RowActions` for why this is not row state.
    @StateObject private var actions = RowActions()
    /// The terminal tabs' open question, rename and refusal: the agents' row
    /// and Lead Agents' (`TerminalTabRow`).
    @StateObject private var sessionDesk = TerminalTabDesk()
    @StateObject private var leadDesk = TerminalTabDesk()
    /// The names a person gave terminal tabs on this Mac.
    @State private var tabNames = PanelPlacement.terminalTabNames()
    /// `MissionTabChoice`, mirrored so the toolbar and ⌘W follow it.
    @State private var leadSelected = ""
    @State private var deliveryOpening = false
    /// The conversation's message field has the caret.
    @State private var chatTyping = false
    /// Stepped by ⌘F while Scouting is on screen.
    @State private var scoutingSearch = 0
    @State private var leadFlipped = false
    /// `MissionTabChoice.chiefSide`, mirrored the same way.
    @State private var leadSide = ChiefSide.chat
    /// Who holds the keyboard among the Dashboard's answer cards.
    @StateObject private var askBand = AskBandState()

    private var snapshot: Snapshot { client.snapshot }

    /// A filter field over four rows is furniture: it costs a permanent band of
    /// the panel to save a scroll that is not happening. It appears once there
    /// are enough rows for finding one to be a task — and stays, of course,
    /// while it holds text or focus.
    private static let filterFloor = 8

    /// How long a row stays in the attention section after it stops needing
    /// anyone. Long enough to cover the gap between one turn ending and the
    /// next tool call — the flap that made rows unclickable — and short enough
    /// that a section called "Needs you" is still telling the truth by the time
    /// you have read it.
    private static let attentionDwell: TimeInterval = 5

    private var totalRows: Int {
        Category.allCases.reduce(0) { $0 + rows($1).count }
    }

    /// One bucket's rows, **less Lead Agents'**: its session lives in
    /// Dark Army's own checkout and would otherwise be listed as work on that
    /// project; its home is the Comm tab, which reads `snapshot.agents`
    /// directly (`CommRules.isMissionRow`, the phone's `FleetView.allRows`
    /// rule). Every bucket the table draws goes through here.
    private func rows(_ category: Category) -> [SectionRow] {
        fleet.rows(category)
    }

    /// The fleet's rows and the folds that read only them, once per change of
    /// the agents or Lead Agents' identity (`FleetFold`).
    private var fleet: FleetFold {
        fleetFolds.fold(agents: snapshot.agents, mission: snapshot.mission)
    }

    /// Every live row, before the filter and before any grouping. One
    /// definition, because the dwell has to be stamped from exactly the list the
    /// sections are built from.
    private var liveRows: [SectionRow] { fleet.live }

    private var showsFilter: Bool {
        !filter.isEmpty || filterFocused || totalRows >= Self.filterFloor
    }

    private var showsProjectFacts: Bool {
        projectFactsVisible(tab: tab, resolvedTab: resolvedTab)
    }

    /// `now` is a live wall clock, never the snapshot's stamp: the line says
    /// how long ago the project was last active, and the fleet section it
    /// reads is only re-sent when it has news — so on a quiet machine an age
    /// taken from the applied frame would stick at whatever it said when the
    /// last thing happened. `facts.lastActive` is an absolute, minute-rounded
    /// stamp, so ageing it against the panel's own clock is the same rule
    /// `ProcessRow`'s AGE column already follows.
    private func factsLine(for name: String, now: Double) -> ProjectFactsLine {
        let rows = gridByProject[name] ?? []
        return ProjectFactsLine.compose(
            branches: rows.map(\.agent.branch),
            running: rows.count,
            facts: snapshot.agents.projectFacts.first { $0.project == name },
            now: now)
    }

    /// Live rows after the filter, still including those that belong in the
    /// band. One definition so the band, the tabs and the filter results cannot
    /// disagree about who matches.
    private var matchingLive: [SectionRow] {
        filter.isEmpty
            ? liveRows
            : liveRows.filter {
                agentMatches($0.agent, filter: filter,
                             card: client.snapshot.board.card(forSession: $0.agent.sessionId))
            }
    }

    private var needsYouCards: [BoardCard] { snapshot.board.needsYouCards() }

    /// Everything waiting on a person, in one list and one count
    /// (`NeedsYou`): a computed property over the snapshot, nothing stored.
    private var needs: NeedsYou {
        NeedsYou.build(rows: NeedsYou.rows(agents: snapshot.agents,
                                           notified: snapshot.notifications,
                                           prompts: snapshot.permissions,
                                           answered: actions.answered,
                                           mission: snapshot.mission),
                       prompts: snapshot.permissions,
                       cards: snapshot.board.cards,
                       answered: actions.answered,
                       // The stamp of the frame the *fleet rows* came from,
                       // not the frame's own clock: a slim frame omits an
                       // unchanged fleet, so a fresher clock would freeze or
                       // slide every age.
                       now: snapshot.agentsStamp,
                       acks: snapshot.inbox.available
                           ? snapshot.inbox.acks + dismissals.held : [],
                       fleet: snapshot.agents,
                       review: snapshot.review,
                       trips: snapshot.board.mergeTrips,
                       proposals: snapshot.settingAsks.proposals,
                       section: snapshot.needsYou)
    }

    /// Land the reader on the surface that can answer the entry.
    ///
    /// What can be answered in place is answered on its card (`AskCard`);
    /// opening goes on: a session entry to the process table, where the
    /// permission bar and the question buttons stand, and a card entry to its agent's row
    /// while that agent is live, else opens the card window. A target that no
    /// longer resolves is a log line and nothing else.
    private func open(item: InboxItem) {
        switch item.target {
        case .session(let id):
            // Staff have no row in the fleet: their own conversation opens.
            if id == snapshot.mission.sessionId { return openMissionTab("") }
            if let tab = snapshot.mission.tabs.first(where: { $0.sessionId == id }) {
                if tab.chief { MissionTabChoice.shared.chiefSide = .chat }
                return openMissionTab(tab.id)
            }
            guard let row = focusableRow(id) else {
                Trace.log("inbox — gone \(id.prefix(8))")
                return
            }
            pressMissionRow(row)
        case .card(let id):
            // A parked decision opens the card, never the agent: the answer
            // box is on the card window (`BoardCardSheet.decisionSection`).
            // The card window, never the board reveal: a reveal draws the
            // card as the opened tile in place, the face a click stopped
            // reaching on 13 Dec 2026 (`BoardRowDensity`), and the answer
            // box is not on it (19 Dec 2026).
            // A review's STOP is on the card too; its worker has finished.
            if let card = client.snapshot.board.cards.first(where: { $0.id == id }),
               NeedsYou.opensCard(item, card) {
                board.openEditor(card, client: client)
                Trace.log("inbox — open card \(card.id)")
                return
            }
            // A card whose assistant is still in the fleet opens that agent's
            // row and its detail tabs, the card one press away; the card
            // itself only once the agent is gone (3 Oct 2026).
            // Lead Agents' own session is no card's row: the card opens.
            if !item.sessionId.isEmpty, !isMissionSession(item.sessionId),
               let row = focusableRow(item.sessionId) {
                show(row)
                return
            }
            guard let card = client.snapshot.board.cards.first(where: { $0.id == id }) else {
                Trace.log("inbox — card gone \(id.prefix(8))")
                return
            }
            board.openEditor(card, client: client)
            Trace.log("inbox — open card \(card.id)")
        case .review(let id):
            // A run waiting on picks opens its own terminal's row, where its
            // assistant is; the panel has no review page.
            guard let run = snapshot.review.run(id: id),
                  let row = focusableRow(run.sessionId) else {
                Trace.log("inbox — review gone \(id.prefix(8))")
                return
            }
            show(row)
        case .project(let root):
            // A paused project opens on the board with its banner and Resume
            // button: the filter widens to the project (never narrowing an
            // empty one) and a selected agent's detail closes, as
            // `showCard(card:)` does.
            guard let trip = snapshot.board.mergeTrips.first(where: { $0.root == root })
            else {
                Trace.log("inbox — trip gone")
                return
            }
            board.includeProjectInFilter(trip.project)
            nav.go(.board, via: .inbox)
            if selected != nil {
                deselect()
                Trace.log("show trip — detail closed")
            }
            revealedForCard = true
            NotificationCenter.default.post(name: .panelOpenBoard, object: nil)
        case .setting(let id):
            // A proposed switch opens Settings at its row, where the strip's
            // Apply is; the entry itself answers nothing.
            guard let proposal = snapshot.settingAsks.proposal(setting: id) else {
                Trace.log("inbox — proposal gone \(id)")
                return
            }
            NotificationCenter.default.post(name: .panelOpenSettingsRow,
                                            object: proposal.rowId)
        }
    }

    /// Rows waiting on the human, extracted rather than copied: a row drawn
    /// twice is two claimants on one selection id. Membership is read off the
    /// same snapshot as everything else — answer the prompt, dismiss the card,
    /// unblock the session, and the row is back under its project on the next
    /// pass. Hard-blocked before merely-waiting, then cards, then the rest of
    /// `waiting`; ties break on start time so the band only reorders when what
    /// it is ranking on actually changes.
    private var attentionRows: [SectionRow] {
        liveRows.filter { inAttention($0) }
            .sorted { a, b in
                let (ra, rb) = (attentionRank(a), attentionRank(b))
                if ra != rb { return ra < rb }
                let (ka, kb) = (startKey(a), startKey(b))
                return ka != kb ? ka > kb : a.agent.sessionId < b.agent.sessionId
            }
    }

    /// Project names that still have a live session, including those extracted
    /// into the band — a tab whose every agent needs you must not vanish.
    /// Name order, `Other` last. Running-count rank used to live here and is
    /// what made the strip reshuffle at tool-call cadence; urgency now lives
    /// in the band and the tab's red dot.
    private var liveProjectNames: [String] { fleet.liveProjectNames }

    /// Every live row under its project, unfiltered, `byStart` inside each.
    /// Tab badges read this count, never a second computation — waiters are
    /// listed on their tab now rather than extracted, so they count here too,
    /// and the badge equals the live rows the tab's table draws. (Abandoned
    /// rows stay out of the badge, as before.)
    private var gridByProject: [String: [SectionRow]] { fleet.gridByProject }

    private var finishedRows: [SectionRow] { rows(.finished) }

    private var abandonedRows: [SectionRow] { rows(.abandoned) }

    /// The strip is the union of everything with something left to show: a
    /// live session, a run finished inside the retention window, or a stuck
    /// job. A tombstone with an empty project lands on the existing `Other`
    /// tab; a project whose sessions have all ended keeps its tab (count 0)
    /// until the last tombstone ages out.
    private var projectTabs: [ProjectTab] { fleet.projectTabs }

    /// Live rows only — the one count rule. The footer sections under a tab
    /// carry their own counts on their headings.
    private var tabCounts: [ProjectTab: Int] { fleet.tabCounts }

    /// Tabs whose project currently has a row in the band — the red dot.
    /// Read from the same `attentionRows` slice the band draws, never rebuilt.
    private var tabFlags: Set<ProjectTab> {
        Set(attentionRows.map { ProjectTab.project($0.agent.project) })
            .union(needsYouCards.map { ProjectTab.project($0.project) })
    }

    private var resolvedTab: ProjectTab? {
        fallbackTab(from: selectedTab, in: projectTabs)
    }

    /// The project tabs + card grid. Hidden by default while the band has
    /// anyone in it; a filter overrides the fold the same way it overrides
    /// a collapsed Finished section — a match you cannot see is no match.
    private var projectsVisible: Bool {
        if attentionRows.isEmpty { return true }
        if !filter.isEmpty { return true }
        return showProjects
    }


    /// Filter results below the band: matching live rows that are not already
    /// drawn above, plus matching records. A match on another tab must not be
    /// invisible — the same rule that used to override collapse.
    private var filterLiveRows: [SectionRow] {
        let needIds = Set(attentionRows.map(\.id))
        return byStart(matchingLive.filter { !needIds.contains($0.id) })
    }

    private var filterRecordRows: [SectionRow] {
        (finishedRows + abandonedRows)
            .filter {
                agentMatches($0.agent, filter: filter,
                             card: client.snapshot.board.card(forSession: $0.agent.sessionId))
            }
    }

    /// The order rows are stacked in: arrival order — the oldest session at
    /// the top, each new one appended at the bottom, nothing above it moving.
    ///
    /// The only sortable fact about an agent that does not change while you look
    /// at it. Everything else the panel knows — idleness, category, cost, context
    /// — moves on its own every few seconds, and a list ordered by a moving
    /// number is one you cannot point at: the row you were reaching for is
    /// somewhere else by the time you get there. A start time is fixed for the
    /// life of the row, so the list only changes when a session actually starts
    /// or ends — and a start is an append that shifts no row above it.
    ///
    /// The nil sentinel is inverted along with the direction: an undated row
    /// takes the *largest* key here, so rows the daemon could not date still
    /// sort to the bottom — an unknown start is not seniority. (`startKey`
    /// keeps its descending-shaped sentinel for `attentionRows`' tie-break;
    /// reused ascending it would top the list with every undated row.) The
    /// session id breaks the remaining ties, because Swift's sort makes no
    /// stability promise and two rows swapping places every tick is the bug
    /// this method exists to fix.
    private func byStart(_ rows: [SectionRow]) -> [SectionRow] {
        FleetFold.byStart(rows)
    }

    private func startKey(_ row: SectionRow) -> Double {
        row.agent.startedAt ?? -.greatestFiniteMagnitude
    }

    /// Whether a section is drawn rolled up. A filter overrides the user's
    /// collapse: it is a request to see the matches, and a match hidden inside a
    /// folded section is indistinguishable from no match at all.
    private func isCollapsed(_ section: PanelSection) -> Bool {
        filter.isEmpty && collapsed.contains(section)
    }

    /// Which surface a visible row is drawn on. The walk order is the draw
    /// order — band, then whatever the content region is showing — and
    /// left/right / up-by-column only apply in the grid.
    private enum RowRegion {
        case band, grid, list
    }

    private struct VisibleItem {
        let row: SectionRow
        let region: RowRegion
        var id: String { row.id }
        var agent: Agent { row.agent }
    }

    /// Every row on screen, in the order they are drawn — which is the order the
    /// arrow keys have to walk: the process table, in arrival order with
    /// waiters in place. History draws no rows, so the arrows walk nothing.
    private var visibleItems: [VisibleItem] {
        if Tab.tucked.contains(tab) { return [] }
        return processRows.map { VisibleItem(row: $0, region: .list) }
    }

    /// The htop table: the current tab's rows in arrival order — oldest first,
    /// a new session appends at the bottom and nothing above it moves. Waiters
    /// are **marked in place** (the red left edge and the red `wait`), never
    /// hoisted: a hoist reorders the list at turn cadence, which is the jump
    /// this table exists to prevent. Cross-tab urgency is carried by the tab's
    /// red dot, the BrandBar count and the banner — a waiter is
    /// listed only where it lives. A filter is a request to see matches, so
    /// it replaces the tab slice.
    private var processRows: [SectionRow] {
        // On the Agents page the arrows walk what it draws.
        if nav.spot.place == .sessions {
            return agentGroups.filter { !isCollapsed($0.section) }.flatMap(\.rows)
        }
        if !filter.isEmpty {
            return byStart(matchingLive) + filterRecordRows
        }
        guard let slices = tabSlices else { return byStart(liveRows) }
        return tabTableRows(
            pilot: slices.pilot,
            live: slices.live,
            finished: slices.finished,
            abandoned: slices.abandoned,
            pilotOpen: !isCollapsed(.pilot),
            liveOpen: !isCollapsed(.active),
            finishedOpen: !isCollapsed(.category(.finished)),
            abandonedOpen: !isCollapsed(.category(.abandoned)))
    }

    /// The selected project tab's three slices, or nil when a filter or no
    /// tab means the flat list. One computation feeding `processRows`, so the
    /// rows drawn and the rows the keyboard walks can never disagree — a collapsed footer's rows
    /// are out of both.
    private var tabSlices:
        (pilot: [SectionRow], live: [SectionRow], finished: [SectionRow],
         abandoned: [SectionRow])? {
        guard filter.isEmpty, case .project(let name) = resolvedTab
        else { return nil }
        let live = byStart(liveRows.filter { $0.agent.project == name })
        return (live.filter { $0.agent.goalPilot },
                live.filter { !$0.agent.goalPilot },
                finishedRows.filter { $0.agent.project == name },
                abandonedRows.filter { $0.agent.project == name })
    }

    private var visibleRows: [Agent] { visibleItems.map(\.agent) }

    /// Columns the overview grid can fit. A 200pt floor lands on two at
    /// the standard 520pt rail — it was three while the rail was 680, and
    /// the board's fourth column bought that cell back as board width. The
    /// floor is two above 340pt of content so a dragged width (360…640,
    /// `FleetRailLayout`) cannot collapse to one.
    private var columnCount: Int {
        let content = railWidth - 28
        let minCol: CGFloat = 200
        let spacing: CGFloat = 8
        return max(2, Int((content + spacing) / (minCol + spacing)))
    }

    var body: some View {
        watchSelection(watchOpening(scaffold.modifier(ChatPictureCover())))
    }

    /// The frame, without the watchers. Split from `body` so the modifier
    /// chain still type-checks.
    private var scaffold: some View {
        // Read once per pass: the sidebar, the toolbar and the dashboard
        // share one result instead of building the list three times.
        let needs = needs
        return WindowScaffold(
            client: client, nav: nav, bands: $bands, columnWidth: $railWidth,
            columnShown: columnShown,
            sidebar: { sidebar(needs: needs) },
            toolbar: { toolbar(needs: needs) },
            banners: { WindowBanners(client: client, openRefusal: sidebarFolded
                              ? nav.agentNotes[.chief] ?? nav.agentNotes[.delivery]
                                  ?? nav.agentNotes[.support] ?? ""
                              : "",
                              paused: nav.spot.place == .board
                                  ? client.snapshot.board.mergeTrips.filter {
                                      board.showsProject($0.project)
                                  } : []) },
            content: { content(needs: needs) },
            column: { sideColumn })
        .onChange(of: [pageCovered, columnShown, chatTyping]) { _, _ in publishCommandState() }
        // The board counts its coral numbers from this one list, and shows
        // one stage at a time in a narrow window.
        .onChange(of: Set(needs.items.compactMap(\.cardId)), initial: true) { _, cards in
            if board.needsYouCards != cards { board.needsYouCards = cards }
        }
        .onChange(of: bands.foldSidebar, initial: true) { _, narrow in
            if board.windowNarrow != narrow { board.windowNarrow = narrow }
        }
        .onChange(of: boardMirror.searchFocused) { _, focused in
            keys.editing = focused || filterFocused || stripEditing
        }
        // The card face's assistant switcher holds the keyboard: the
        // monitor stands aside so the arrows reach the row.
        .onChange(of: boardMirror.switcherFocused) { _, holder in
            keys.controlFocused = holder != nil || askBand.holding
        }
        // A card being answered holds it the same way.
        .onChange(of: askBand.holding) { _, holding in
            keys.controlFocused = holding || boardMirror.switcherFocused != nil
        }
        // ⌘/'s sheet; a sheet, so the key monitor's sheet guard hands it
        // every key.
        .sheet(isPresented: $keysLegendShown) {
            ShortcutSheet(close: { keysLegendShown = false })
        }
        // Nothing under it is `.disabled` while it is up: `isEnabled`
        // propagates into the sheet and would grey out its own Cancel.
        .sheet(isPresented: $adhocSheetShown) { adhocSheet }
        .sheet(item: $quietShown) { launch in
            QuietTerminalSheet(launch: launch, client: client,
                               close: { quietShown = nil })
        }
        .sheet(item: $firstVisit.pending) { ask in
            FirstVisitSheet(place: ask.place,
                            cancel: { firstVisit.pending = nil },
                            open: { firstVisit.confirm(ask) })
        }
        .onReceive(NotificationCenter.default.publisher(for: .panelShowSetup)) { _ in
            showSetupAgain()
        }
        // Find anything floats over the frame (no sheet).
        .overlay(alignment: .top) { findPanel }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
        // The window's content runs under its hidden title row
        // (`fullSizeContentView`): the sidebar and the toolbar are drawn there.
        .ignoresSafeArea(.container, edges: .top)
        .preferredColorScheme(.dark)
    }

    private var columnShown: Bool {
        nav.column.shown(nav.spot.place, overlay: bands.overlayColumn)
    }

    private var sidebarFolded: Bool { nav.sidebarFolded || bands.foldSidebar }

    private func sidebar(needs: NeedsYou) -> some View {
        WindowSidebar(
            client: client, board: board,
            place: nav.spot.place, folded: sidebarFolded, needs: needs,
            terminalCount: scopedTerminalEntries.count,
            agentCount: AgentsPageRules.inScope(liveRows, projects: boardMirror.projectFilter).count,
            // The window buttons do not scale with the panel's text size.
            topInset: 44 / PanelScale.factor(client.context.settings.panelScale) - 8,
            onPlace: { goPlace($0, via: .chip) },
            onAgent: { _, tab in openMissionTab(tab) },
            notes: $nav.agentNotes)
    }

    private func toolbar(needs: NeedsYou) -> some View {
        let place = nav.spot.place
        let mood = ChiefBannerRules.mood(in: client.snapshot)
        let columnWaiting = self.columnWaiting(at: place)
        let asked = mood == .needsYou
            ? "The Chief Agent is asking · \(WindowCommands.glyph(.column)) shows him"
            : "Questions wait in his queue · \(WindowCommands.glyph(.column)) shows them"
        let hint = columnWaiting && !columnShown
            ? asked : FleetRailLayout.tooltip(hidden: !columnShown, at: place)
        // The line, menu and freshness of these move with their own state.
        return PageWatch(state: library) { PageWatch(state: scouting) { PageWatch(state: autopilot) {
            DetailWatch(memory: detailMemory) { WindowToolbar(
            client: client, bar: placeBar(for: place), board: board,
            needs: needs.count, folded: sidebarFolded,
            canBack: nav.canBack, canForward: nav.canForward,
            columnOpen: columnShown, columnWaiting: columnWaiting, columnHint: hint,
            searchRequest: searchRequest,
            onCompact: { nav.toolbarCompact = $0 },
            onBack: { perform(.back) },
            onForward: { perform(.forward) },
            onLabel: { pressLabel() },
            onColumn: { perform(.column) },
            onNewCard: { perform(.newCard) },
            onFind: { perform(.find) },
            onShortcuts: { perform(.shortcuts) },
            onFlags: { perform(.flags) },
            onManualChecks: { perform(.manualChecks) },
            onSettings: { perform(.settings) },
            onSearchFocus: { typing in
                setStripEditing(typing)
                if place == .board { board.searchFocused = typing }
            },
            onNewTerminal: offersAdhocTerminal ? { perform(.newTerminal) } : nil,
            listShown: $needsShown,
            list: {
                AnyView(NeedsYouList(
                    needs: needs, agents: client.snapshot.agents,
                    open: { item in
                        needsShown = false
                        PanelUsage.shared.stamp(.inbox)
                        self.open(item: item)
                    },
                    close: { needsShown = false },
                    dismiss: dismissals.controls(available: client.snapshot.inbox.available),
                    snapshot: client.snapshot))
            }) } } } }
        .onChange(of: bands) { _, now in nav.bandsChanged(now) }
        // Escape closes the list before it goes anywhere.
        .onChange(of: needsShown) { _, _ in syncKeyFlags() }
    }

    /// Something of his waits where only the column would show it. Never on
    /// his own page, where the middle shows both sides.
    private func columnWaiting(at place: WindowPlace) -> Bool {
        AgentSide(place) == nil && !onHisPage
            && (ChiefBannerRules.mood(in: client.snapshot) == .needsYou
                || ChiefQueueRules.queueIsUrgent(snapshot.mission.chiefAsks))
    }

    /// The middle column is his: chat, terminal or queue.
    private var onHisPage: Bool {
        ChiefPlacement.middleShowsChief(
            missionShown: missionOnScreen,
            chiefSelected: ChiefPlacement.chiefSelected(
                at: nav.spot.place, chosen: MissionTabChoice.shared.selected,
                mission: client.snapshot.mission))
    }

    /// The side a press about a question lands on.
    private var chiefLanding: ChiefSide {
        ChiefSideRules.landing(
            asking: chiefOwnQuestionShown,
            awake: ChiefQueueRules.awakeCount(snapshot.mission.chiefAsks))
    }

    /// The board's View menu: the epics switch and the order inside a
    /// column. Stays in a narrow bar, as its icon.
    private var viewMenu: PlaceMenu {
        let chosen = boardMirror.sort
        // One project shown has nothing to sort by project, unless it is
        // already the choice.
        let offered = BoardSort.allCases.filter {
            $0 != .project || chosen == .project || boardMirror.projectFilter.count != 1
        }
        return PlaceMenu(
            title: "View", symbol: "slider.horizontal.3",
            rows: [(id: "epics", title: "Show cards in epics",
                    on: boardMirror.showsEpics)],
            parts: [("Sort cards by", offered.map {
                        (id: "sort:" + $0.rawValue, title: $0.word, on: $0 == chosen)
                    }),
                    ("", [(id: "turn", title: "Turn the order round",
                           on: boardMirror.sortTurned)])],
            shrinks: true,
            pick: pickView)
    }

    /// One press in the View menu: the board first, so it does not wait for
    /// the push.
    private func pickView(_ id: String) {
        switch id {
        case "epics":
            let shown = !board.showsEpics
            board.setShowsEpics(shown)
            Panel.send(action: "set_board_show_epics", value: shown)
            PanelUsage.shared.settingChanged(
                "set_board_show_epics", control: .toggle, on: shown, from: .viewMenu)
        case "turn":
            let turned = !board.sortTurned
            board.setSortTurned(turned)
            Panel.send(action: "set_board_sort_turned", value: turned)
            PanelUsage.shared.settingChanged(
                "set_board_sort_turned", control: .toggle, on: turned, from: .viewMenu)
        default:
            let next = BoardSort.named(String(id.dropFirst("sort:".count)))
            board.setSort(next)
            Panel.send(action: "set_board_sort", value: next.rawValue)
            PanelUsage.shared.settingChanged(
                "set_board_sort", control: .pick, from: .viewMenu, choice: next.rawValue)
        }
    }

    /// What the toolbar says for one place.
    private func placeBar(for place: WindowPlace) -> PlaceBar {
        if !dashboardOpen, !agentBesideBoard, let row = detailRow { return agentBar(row) }
        let shown = boardMirror.projectFilter
        var bar = PlaceBar(title: place.title, detail: WindowToolbar.detail(
            shown: shown, order: client.snapshot.board.projects.map(\.name), link: client.link,
            blocked: !client.context.apiBlocked.isEmpty))
        if place == .chief {
            bar.detail = ChiefColumnRules.headline(ChiefBannerRules.mood(in: client.snapshot))
                + " \u{00B7} " + bar.detail
        }
        switch place {
        case .board:
            bar.search = .board
            // The first to go where the bar is short of room: Settings has
            // the same switch.
            if !nav.toolbarCompact {
                bar.segments = [("cards", "Cards"), ("lines", "Lines")]
                bar.segment = Binding(
                    get: { boardMirror.compactCards ? "lines" : "cards" },
                    set: { choice in
                        let lines = choice == "lines"
                        guard board.compactCards != lines else { return }
                        board.compactCards = lines
                        Panel.send(action: "set_board_compact", value: lines)
                    })
            }
            bar.menu = viewMenu
            let order = BoardSort.words(boardMirror.sort, turned: boardMirror.sortTurned)
            if !order.isEmpty { bar.detail += " \u{00B7} " + order }
        case .library:
            bar.search = .page(library.search)
            bar.freshness = library.freshness
            if library.sourcesInMenu {
                bar.menu = PlaceMenu(
                    title: library.source.title, symbol: library.source.symbol,
                    rows: LibrarySource.allCases.map {
                        (id: $0.rawValue, title: $0.title, on: $0 == library.source)
                    } + [(id: LibraryView.lessons, title: LibraryView.lessons, on: false)],
                    pick: {
                        if $0 == LibraryView.lessons { openLessons() }
                        else { library.show(LibrarySource.named($0)) }
                    })
            }
        case .history: fillHistoryBar(&bar)
        case .autopilot:
            bar.search = .page(autopilot.search)
            if autopilot.lessonsShown {
                bar.detail = "Lessons for every pilot"
            } else {
                bar.freshness = autopilot.freshness
            }
        case .terminals:
            bar.detail = TerminalsPage.detail(
                scopedTerminalEntries, windowed: windowedTerminals, place: bar.detail,
                heard: snapshot.generatedAt != 0)
        default: bar.search = .find
        }
        if WindowPlace.agents.contains(place) {
            bar.segments = [("chat", "Chat"), ("terminal", "Terminal")]
            // Neither is lit while his page shows the Queue side.
            bar.segment = Binding(get: {
                onHisPage && leadSide == .queue ? "" : leadShowsChat ? "chat" : "terminal"
            }, set: {
                if onHisPage { MissionTabChoice.shared.chiefSide = .chat }
                showLeadChat($0 == "chat")
            })
        }
        if !shown.isEmpty {
            bar.buttons = [LookBarButton(id: "show_all", symbol: "rectangle.stack",
                                         label: "Show all projects — \(WindowCommands.glyph(.allProjects))",
                                         action: { perform(.allProjects) })]
        }
        if place == .terminals {
            bar.buttons.append(LookBarButton(
                id: "git", symbol: "arrow.triangle.branch", label: "Git: the project's changes",
                isOn: terminalsShowGit, action: { terminalsShowGit.toggle() }))
        }
        if Self.keyedPages.contains(place) {
            bar.buttons.insert(
                LookBarButton(id: "refresh", symbol: "arrow.clockwise",
                              label: "Refresh — \(WindowCommands.glyph(.refresh))",
                              action: { refreshPage(place) }), at: 0)
        }
        return bar
    }

    /// The places with a Refresh and a main button of their own.
    private static let keyedPages: Set<WindowPlace> = [.library, .history, .autopilot]

    /// The Scouting page is on screen: the Scout Agent's side panel is open.
    private var scoutingShown: Bool { nav.spot.place == .scout && columnShown }

    /// History's bar: the days, the assistants, and the project its answer is
    /// about, which the sidebar chooses.
    private func fillHistoryBar(_ bar: inout PlaceBar) {
        let client = client
        bar.freshness = client.historyFreshness
        if !client.link.isSilent {
            bar.detail = client.snapshot.board.projects
                .first { !client.historyRoot.isEmpty && $0.root == client.historyRoot }?.name
                ?? "All projects"
        }
        let narrow = nav.toolbarCompact
        bar.segments = Insights.ranges.map {
            ($0, narrow ? String($0.dropLast()) + " d" : Insights.rangeLabel($0))
        }
        bar.segment = Binding(get: { client.historyRange }, set: { range in
            guard client.historyRange != range else { return }
            client.historyRange = range
            PanelAnalytics.track("history_range_changed", ["range": range])
        })
        bar.menu = HistoryAssistants.menu(claude: client.historyClaude, grok: client.historyGrok) {
            (client.historyClaude, client.historyGrok) = $0
        }
    }

    /// The toolbar of an agent whose page covers the place: its name, state
    /// and tabs (`AgentPaneBar`).
    private func agentBar(_ row: SectionRow) -> PlaceBar {
        let agent = row.agent
        let card = client.snapshot.board.card(forSession: agent.sessionId)
        let memory = detailMemory
        let tabs = AgentPaneBar.tabs(agent, carded: card != nil)
        var bar = PlaceBar(title: AgentPaneBar.title(agent, card: card),
                           detail: AgentPaneBar.detail(agent, card: card))
        bar.after = AnyView(AgentStateLine(agent: agent, category: row.category,
                                           estimate: card?.runEstimate,
                                           asOf: client.snapshot.agentsStamp,
                                           ticking: client.visible))
        if tabs.count > 1 {
            bar.segments = tabs.map { ($0.rawValue, $0.title) }
            bar.hints = AgentTabs.hints(tabs)
            bar.segment = AgentTabs.choice(agent, tabs: tabs, memory: memory)
        }
        bar.buttons = AgentPaneBar.buttons(
            agent,
            onShowCard: card == nil ? nil : {
                followProject(of: agent)
                showCard(session: agent.sessionId)
            },
            onJump: {
                followProject(of: agent)
                actions.jump(agent, client: client)
            })
        bar.ownRowBelow = AgentPaneBar.toolbarFits
        bar.onHolds = { memory.toolbarHolds(tabs: $0) }
        return bar
    }

    /// Refresh always reads again.
    private func refreshPage(_ place: WindowPlace) {
        switch place {
        case .library: library.refresh()
        case .history:
            Task { @MainActor [client] in await client.refreshHistory() }
        case .scout: if scoutingShown { scouting.refresh() }
        case .autopilot:
            if autopilot.lessonsShown { autopilot.lessons.reload += 1 } else { autopilot.refresh() }
        default: break
        }
    }

    /// The page's one marked button, what ⌘↩ presses.
    private func mainPress(for place: WindowPlace) -> LookVerb? {
        guard !pageCovered else { return nil }
        switch place {
        case .library: return LibraryActions(state: library, client: client).mainPress
        case .board where nav.spot.agent == nil:
            return BoardPickActions(state: board, client: client).mainPress
        case .scout:
            // Never against the message field or the terminal beside it.
            guard scoutingShown, !chatTyping, !keys.terminalFocused else { return nil }
            return ScoutingActions(page: scouting, client: client).createVerb
        case .autopilot: return autopilotActions.mainPress
        case .history:
            guard let finding = client.insightsFetched.value.flatMap({
                InsightsFindingRules.filled($0.findings, open: history.findingOpen)
            }) else { return nil }
            return LookVerb(id: finding.id, title: finding.verbLabel, role: .main) {
                historyFinding(finding)
            }
        default: return nil
        }
    }

    /// The Needs you list, Find anything or the floating Chief column is drawn
    /// over the page: its button is not pressed from the keyboard.
    private var pageCovered: Bool {
        needsShown || paletteShown
            || (columnShown && bands.overlayColumn && nav.spot.place != .scout)
    }

    /// The path of what the Library has chosen.
    private func copyChosenPath() {
        guard page == .reports else { return }
        let path = LibraryActions(state: library, client: client).chosenPath
        if !path.isEmpty { LibraryFiles.copy(path) }
    }

    private func pressLabel() {
        if client.link.isSilent {
            Task { @MainActor in await client.refresh() }
        } else if needs.count > 0 {
            needsShown.toggle()
        }
    }

    /// The place's own content. The board is **mounted unconditionally** and
    /// merely covered while something else is up: unmounting it would reset
    /// its `@State` (the applied card-focus mark, the drafts sheet, the scroll
    /// proxy). Covered means opacity 0, no hit-testing and hidden from
    /// VoiceOver, and **never `.disabled`**: `isEnabled` propagates into every
    /// presentation the board owns.
    @ViewBuilder
    private func content(needs: NeedsYou) -> some View {
        if !client.context.apiBlocked.isEmpty {
            LookEmptyPage(symbol: "exclamationmark.triangle",
                          title: "Dark Army's address on this Mac is taken",
                          detail: client.context.apiBlocked)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else if client.link == .connecting && client.snapshot.generatedAt == 0 {
            LookLoading("Connecting to Dark Army")
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else {
            // While nothing is enrolled the welcome stands in the
            // Dashboard's place as it does in the Board's.
            let dashboardCovers = dashboardOpen && !checklistCentred
            widePane
                .opacity(dashboardCovers ? 0 : 1)
                .allowsHitTesting(!dashboardCovers)
                .accessibilityHidden(dashboardCovers)
                // Its hands off too: the covered detail kept its tracking
                // areas live, so the pointer over a dashboard button was
                // answered by whatever lay underneath it.
                .cursorAffordances(!dashboardCovers)
                .overlay {
                    if dashboardCovers {
                        VStack(spacing: 0) {
                            if onboarding.placement != .none {
                                checklistView(centred: false)
                            }
                            dashboard(inbox: needs.items)
                        }
                    }
                }
                .safeAreaInset(edge: .top, spacing: 0) { firstHourStrip }
        }
    }

    /// Find anything, floating over the frame.
    @ViewBuilder
    private var findPanel: some View {
        if paletteShown {
            ZStack(alignment: .top) {
                Color.black.opacity(0.25)
                    .contentShape(Rectangle())
                    .onTapGesture { closeFind() }
                    .accessibilityHidden(true)
                CommandPaletteView(entries: paletteEntries,
                                   choose: { action in
                                       palettePending = action
                                       closeFind(restore: false)
                                       let before = nav.spot
                                       runPalettePending()
                                       if nav.spot == before { paletteReturn.restore() }
                                   },
                                   close: { closeFind() })
                    .lookGlass(in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .shadow(color: .black.opacity(0.4), radius: 24, y: 8)
                    .padding(.top, 70)
            }
        }
    }

    private func openFind() {
        guard !paletteShown, !keysLegendShown else { return }
        // A hosted terminal is an AppKit view and keeps the caret unless it
        // is let go of; the search field then takes it.
        let window = mainWindow ?? NSApp.keyWindow
        paletteReturn.remember(window)
        window?.makeFirstResponder(nil)
        paletteShown = true
    }

    /// `restore` gives the caret back: true on a plain close, false when the
    /// window has moved elsewhere.
    private func closeFind(restore: Bool = true) {
        guard paletteShown else { return }
        paletteShown = false
        if restore { paletteReturn.restore() }
    }

    private func watchOpening<V: View>(_ base: V) -> some View {
        base
        .onReceive(ChatNewest.shared.changed) {
            if nav.commandState.newestMessage != ChatNewest.shared.can { publishCommandState() }
        }
        // The dwell is re-stamped from every snapshot, including the first: a
        // panel opened onto a row that is already blocked must draw it in the
        // attention section, not five seconds later.
        .onAppear {
            AskPresses.shared.attach(client: client, actions: actions)
            ChatMerge.shared.attach(board: board, client: client)
            refreshAttentionHold()
            syncKeyFlags()
            selectTopAttentionIfNeeded()
            syncFocus()
            DictationFocus.install()
            logDictationGate()
            advanceChecklist()
        }
        .onReceive(navigationRequests, perform: receiveNavigation)
        .modifier(NeedAskedSync(live: client.live, asked: { id in
            needAsked = id
            syncFocus()
        }, sync: syncFocus))
        .onAppear { prepareNav() }
        .onChange(of: nav.spot) { old, now in placeChanged(from: old, to: now) }
        .modifier(TerminalTabSync(
            closable: closableTab,
            asking: sessionDesk.question != nil || leadDesk.question != nil,
            keys: keys, publish: { publishCommandState() }))
        .onReceive(MissionTabChoice.shared.$flipped) { leadFlipped = $0 }
        .onReceive(MissionTabChoice.shared.$chiefSide) { leadSide = $0 }
        .onReceive(MissionTabChoice.shared.$selected) { id in
            leadSelected = id
            // A tab closed meanwhile names no place, and is no main Lead.
            guard id.isEmpty || client.snapshot.mission.tabs.contains(where: { $0.id == id })
            else { return }
            if missionPlace(for: id) == .leads { lastLeadTab = id }
            if terminalsMission { nav.follow(missionPlace(for: id)) }
        }
        .onChange(of: snapshot.generatedAt) { old, at in
            // Every frame, not only a changed list: a held Dismiss also
            // leaves on the first frame composed after it was accepted.
            dismissals.settle(published: snapshot.inbox.acks, at: at)
            AskPresses.shared.prune()
            // After the settle, so a row it just let back keeps its words.
            if !dismissals.refusals.isEmpty { dismissals.keepRefusals(listed: needs.items) }
            publishCommandState()
            // The first live picture answers the opening's question again,
            // unless a person or a request has moved the window meanwhile.
            if old == 0, nav.moves == 0 { openWhereItBelongs() }
            // A banner can name a session this panel has not been told about yet
            // — the tap and the next snapshot race, and the tap usually wins.
            // An unapplied request simply waits for the row to exist.
            syncFocus()
            // The open's aim ran against a frozen snapshot; this is the
            // first live one, so a waiter that appeared while the panel was
            // hidden is aimed at now — unless something is already selected
            // or a card reveal is holding the board. One-shot either way,
            // and the card hold has done its job once this is decided. The
            // hold is *not* cleared on a snapshot that spends no aim: the
            // `visible` didSet publishes a held frame synchronously, so this
            // handler can run in the same flush as — and, by declaration
            // order, before — the `focus.shown` aim the hold exists for.
            if aimPendingSinceShown {
                let aim = RailLayout.aimAfterSnapshot(
                    pending: aimPendingSinceShown, selected: selected,
                    revealedForCard: revealedForCard)
                aimPendingSinceShown = false
                revealedForCard = false
                if aim { selectTopAttentionIfNeeded() }
            }
            advanceChecklist()
            refreshAttentionHold()
            let needing = Set(liveRows.filter(needsHuman).map(\.agent.id))
            let prompted = Set(liveRows.compactMap { prompt(for: $0.agent) != nil ? $0.agent.id : nil })
            actions.pruneSending(needing, prompted: prompted)
            // A confirmed Stop clears when the fleet stops calling the row live
            // — it leaves the live buckets for `finished`, or the daemon marks
            // it dead. Retire clears the same way: the record it deletes is
            // gone from the snapshot entirely.
            let live = Set(liveRows.filter { $0.agent.alive != false }.map(\.agent.id))
            actions.pruneStopping(live)
            // A session the snapshot no longer lists is forgotten by the
            // detail memory — against the whole snapshot, never
            // `processRows`, which is one project tab's slice. Each assigns
            // only on a change, so a snapshot that prunes nothing publishes
            // nothing.
            let agents = client.snapshot.agents
            detailMemory.prune(keeping: { agents.row(session: $0) != nil })
            // A row that gained or lost its terminal or its card gains or
            // loses the tabs the chords switch.
            keys.detailTabsShown = shownTabs
            // And a confirmed Wrap up clears on the same evidence: `/clear` ends
            // the session id and starts a new one, so the row this was pressed
            // on stops being listed. Its own 12s backstop covers a clear that
            // never lands.
            actions.pruneWrapping(live)
        }
        .onChange(of: keys.event) { _, event in
            if let event { handle(event.intent) }
        }
        .onChange(of: filterFocused) { _, focused in
            // The monitor has to know whether letters are being typed or aimed.
            keys.editing = focused || stripEditing || board.searchFocused
        }
        // `client.visible` is the SSE gate and is written by the occlusion
        // callback too — a window covered and uncovered, a card window
        // closing over it. Aiming the selection off it would reopen a detail
        // the reader had just closed. The aim rides `focus.shown`, which
        // only the stdin `show`/`toggle` path bumps, and only when the panel
        // was not already on screen; the gate keeps its one job.
        // The chatter clocks read the same flag, from the environment, so no
        // typed line or caret under this window wakes while it is hidden.
        .environment(\.agentChatterRunning, client.visible)
        .onChange(of: client.visible) { _, visible in
            if visible {
                PanelUsage.shared.back()
                syncFocus()
            } else {
                PanelUsage.shared.away()
                // Off screen: a pending open aim and a card hold are both
                // about a panel somebody is looking at.
                aimPendingSinceShown = false
                revealedForCard = false
                // A switcher focused on a panel nobody can see must not
                // leave the key monitor standing aside. The focus itself is
                // released by `AppDelegate` (`releaseSwitcherFocus`), which
                // resigns the first responder so the row's own `onChange`
                // clears this; the by-hand clear is the floor underneath.
                board.switcherFocused = nil
                askBand.reset()
                keys.controlFocused = false
                // Deliberately **not** the checklist's opening: this gate
                // flips when a terminal covers the panel, which is the
                // newcomer's own next step. The opening ends on
                // `focus.hidden`, the put-away path, below.
            }
        }
        // The panel was put away (Escape, ⌘W, the status-item toggle): the
        // checklist's opening is over. A completed checklist is drawn until
        // this and then never again; one still showing keeps its place and
        // resumes on the next opening (`Opening.reset` is sticky), so a
        // session arriving while the panel is away completes it rather
        // than skipping it.
        .onChange(of: focus.hidden) { _, _ in
            onboarding.reset()
            // The floor under `releaseSwitcherFocus`, as above.
            board.switcherFocused = nil
            askBand.putAway()
            keys.controlFocused = false
        }
        .onChange(of: focus.shown) { _, _ in
            askBand.comeBack()
            // The snapshot this aims against may be the one frozen at the
            // last hide; the next snapshot gets one more go.
            aimPendingSinceShown = true
            // A banner, a card, the talk bubble or a menu that moved the
            // window while it was away keeps where it moved it.
            if snapshot.generatedAt != 0, nav.openOnShow(needs: needs.count) {
                aimPendingSinceShown = false
            }
            selectTopAttentionIfNeeded()
            // After, never before: a panel opened *by* a banner is opening
            // to show one row, and the default selection must not be the
            // last word on which one.
            syncFocus()
        }
        .onChange(of: focus.request) { _, _ in syncFocus() }
        .onChange(of: drilled) { _, _ in syncKeyFlags() }
        .onChange(of: tab) { _, _ in syncKeyFlags() }
        // Product analytics: the view on show, derived from what is drawn
        // (`PanelUsage`, `docs/analytics.md`). Reported on a change, never
        // polled.
        .onAppear { reportUsage() }
        .onChange(of: usageKey) { _, _ in reportUsage() }
        // Only the filter's emptiness is a key flag; the text itself redraws
        // the rail's shell alone, and the window follows a pause later.
        .onReceive(agentFilter.$text.map(\.isEmpty).removeDuplicates()
            .receive(on: RunLoop.main)) { _ in syncKeyFlags() }
        .onReceive(agentFilter.settled) { filterSettled = $0 }
        // Not dead: observing `filterSettled` makes this body depend on the
        // settled filter text, so the list redraws when it settles. Do not
        // delete it without reading `filterSettled` where it matters.
        .onChange(of: filterSettled) { _, _ in }
        .onChange(of: client.historyRange) { _, _ in
            history.findingOpen = ""
        }
        .onChange(of: client.historyRoot) { _, _ in
            history.findingOpen = ""
        }
    }

    /// Drops a selection whose row is no longer listed. Also run from the
    /// rail's shell on every keystroke in the filter, so the detail pane does
    /// not keep an agent the filter just hid until the typing pause ends.
    /// Whether opening the panel aims the selection at the top waiter — off
    /// with the agents table.
    private var aimsAtAttention: Bool { false }

    private func reaimIfSelectionLeft() {
        var ids = Set(visibleRows.map(\.id))
        if let selected, openableRow(selected) != nil { ids.insert(selected) }
        if RailLayout.reaimAfterListChange(selected: selected, listed: ids) {
            nav.closeAgent(byPerson: false)
            selectTopAttentionIfNeeded()
        }
    }

    private func watchSelection<V: View>(_ base: V) -> some View {
        base
        // A selection is a pointer into a list the daemon rewrites every few
        // seconds. When the row it names goes — finished, evicted, filtered out
        // — the highlight has to go with it, or D and S would be aimed at
        // nothing while looking aimed at something.
        // Only a *pruned* selection re-aims: a detail the reader closed on
        // purpose must not reopen on the next snapshot that reshuffles the
        // list. Opening the panel still lands on whoever needs you.
        .onChange(of: visibleRows.map(\.id)) { _, _ in reaimIfSelectionLeft() }
        // There is deliberately no onChange re-aiming the selection when a row
        // leaves attention: the row keeps its slot in the table, so the
        // highlight stays on it — following the status was the highlight-jump.
        .onChange(of: selected) { _, now in
            if stripEditing { setStripEditing(false) }
            // A new selection is where Return and Space act: a control
            // focused before it gives up its claim (one cursor, never two).
            FocusedControls.shared.clear()
            // The focus hold is about one row, and it ends the moment the
            // selection is somewhere else — by key, by click, or by the row
            // going away.
            if now != focusedRow { focusedRow = nil }
            if now != terminalRequest?.agentId { terminalRequest = nil }
            // The board stays mounted under the detail; a caret left in its
            // search field would keep eating letters behind an opaque pane.
            if now != nil, tab.showsFleet, board.searchFocused {
                board.searchFocused = false
            }
            // Escape reads `detailOpen` off the router, and the selection is
            // half of that answer.
            syncKeyFlags()
        }
        .onChange(of: projectTabs) { _, tabs in
            let next = fallbackTab(from: selectedTab, in: tabs)
            if next != selectedTab {
                if selectedTab != nil {
                    Trace.log("tab fallback \(next?.title ?? "—")")
                }
                selectedTab = next
            }
            if case .project(let name) = drilled,
               !tabs.contains(.project(name)) {
                popDrill()
            }
        }
        // The project rail is the window's selection: one project chosen there
        // turns Fleet to that project's tab, where it has one, and every
        // other view with a project of its own follows (`followRail`).
        .onChange(of: boardMirror.projectFilter) { _, chosen in
            followRail(chosen)
            guard let tab = ProjectRailRules.fleetTab(for: chosen, in: projectTabs),
                  tab != selectedTab else { return }
            selectedTab = tab
        }
        // A prompt hidden on press stays hidden until the daemon stops listing
        // it, and is then forgotten: ids are five letters and do come round
        // again, and one remembered forever would swallow a real prompt later.
        .onChange(of: snapshot.permissions.map(\.requestId)) { _, ids in
            actions.pruneAnswered(Set(ids))
        }
    }

    // MARK: - Keyboard

    private func handle(_ intent: TriageIntent) {
        switch intent {
        case .focusFilter:
            // The agents table and its filter field left the right side with
            // the Chief column; there is no field for the key to focus.
            break
        case .clearFilter:
            // An edit is left before anything is cleared.
            if page == .reports, library.editing != nil { library.leaveEdit(); break }
            // The search of the page on show, and no other's.
            if page == .reports { library.clearSearch() }
            if scoutingShown { scouting.search.text = "" }
            if page == .autopilot { autopilot.search.text = "" }
            filter = ""
            filterFocused = false
            board.searchFocused = false
        case .endEditing:
            // Only the flags. The caret is released by the monitor resigning
            // first responder on the window — the reply field's `@FocusState`
            // lives inside its own view, and reaching down into it from here is
            // exactly the two-copies-of-one-state mistake `RowActions` records.
            filterFocused = false
            board.searchFocused = false
            setStripEditing(false)
            if page == .reports { library.leaveEdit() }
        case .up:
            if !walkPage(step: -1) { move2D(dx: 0, dy: -1) }
        case .down:
            if !walkPage(step: 1) { move2D(dx: 0, dy: 1) }
        case .left:
            move2D(dx: -1, dy: 0)
        case .right:
            move2D(dx: 1, dy: 0)
        case .window(let command):
            perform(command)
        case .nextTab:
            perform(.nextView)
        case .prevTab:
            perform(.previousView)
        case .toggleKeys:
            perform(.shortcuts)
        case .back:
            popDrill()
        case .deselect:
            deselect()
        case .closeList:
            needsShown = false
        case .leavePlace:
            leavePlace()
        case .showSummary, .showCard, .showChat, .showTerminal:
            if let shown = shownDetail(), let tab = AgentPaneBar.tab(intent),
               shown.tabs.contains(tab) {
                CommFocusGesture.arm()
                shown.memory.setTab(tab, for: shown.session)
            }
        case .open:
            // Space scrolls the Library's reader.
            if page == .reports { library.scrollRequest += 1; break }
            if let item = selectedItem {
                if item.region == .band {
                    // Space unfolds the strip message. There is no in-place
                    // tile expansion.
                    toggleFullText(item.agent)
                } else if item.region == .grid {
                    // Same gesture as a click on the card: drill, then open
                    // the row. `drillTarget` keeps it aimed at the *tab*.
                    if let target = drillTarget(for: resolvedTab) {
                        openCard(item.agent, target: target)
                    }
                } else {
                    open(item.agent, scroll: scroller)
                }
            }
        case .jump:
            if page == .reports { break }
            if let agent = selectedAgent { actions.jump(agent, client: client) }
        case .dismiss:
            if let agent = selectedAgent { actions.dismiss(agent, client: client) }
        case .stop:
            if let agent = selectedAgent { actions.stop(agent, client: client) }
        case .retire:
            if let agent = selectedAgent { actions.retire(agent, client: client) }
        case .wrapUp:
            if let agent = selectedAgent { actions.wrapUp(agent, client: client) }
        }
    }

    private var selectedItem: VisibleItem? {
        guard let selected else { return nil }
        return visibleItems.first { $0.id == selected }
    }

    private var selectedAgent: Agent? { selectedItem?.agent }

    /// ↑/↓ in the Library and on Autopilot choose in the page's list and never
    /// reach the fleet. True when it took the key.
    private func walkPage(step: Int) -> Bool {
        if page == .autopilot {
            autopilotActions.walk(step: step)
            return true
        }
        guard page == .reports else { return false }
        LibraryActions(state: library, client: client)
            .walk(step: step, scope: boardMirror.projectFilter)
        return true
    }

    /// Walk the drawn order. The band is a single column (up/down only);
    /// the project grid is the two-column surface. A down step that would
    /// leave the band lands on the first project card. The ends do not wrap.
    private func move2D(dx: Int, dy: Int) {
        // An open page owns the arrows' surface: walking the rail under it
        // would pick a row and close the page from beneath the reader.
        guard page == nil, !terminalsOpen else { return }
        // With no agents table on the right, an arrow only walks between
        // agents while one is already open; from the board it picks nothing.
        guard selected != nil, !dashboardOpen else { return }
        let items = visibleItems
        guard !items.isEmpty else { return }
        // Arming is aimed at the row it was pressed on. Moving off that row
        // cancels it rather than carrying a loaded Stop somewhere else.
        actions.disarm()
        // The row the keyboard is on, or — failing that — **the row you are
        // looking at**. Opening a row with the mouse and then pressing ↑ used
        // to jump the selection to the last row in the panel, several screens
        // down, which reads as the highlight vanishing: nothing on screen is
        // marked and the thing that moved is out of sight. An unfolded row is
        // as clear a statement of where you are as a selected one.
        let anchor = selected ?? expanded
        let index: Int
        if let anchor, let i = items.firstIndex(where: { $0.id == anchor }) {
            index = i
        } else {
            let forward = dy > 0 || (dy == 0 && dx > 0)
            selected = items[forward ? 0 : items.count - 1].id
            scrollToSelected()
            return
        }
        let current = items[index]
        let next: Int
        switch current.region {
        case .band, .list:
            if dx != 0 { return }
            next = min(max(index + dy, 0), items.count - 1)
        case .grid:
            let gridStart = items.firstIndex(where: { $0.region == .grid }) ?? index
            let gridEnd = items.lastIndex(where: { $0.region == .grid }) ?? index
            let cols = max(columnCount, 1)
            if dx != 0 {
                let candidate = index + dx
                if candidate < gridStart || candidate > gridEnd { return }
                next = candidate
            } else {
                let candidate = index + dy * cols
                if candidate < gridStart {
                    next = max(0, gridStart - 1)
                } else if candidate > gridEnd {
                    next = gridEnd
                } else {
                    next = candidate
                }
            }
        }
        selected = items[next].id
        scrollToSelected()
    }

    private func scrollToSelected() {
        guard let selected, visibleItems.contains(where: { $0.id == selected })
        else { return }
        Motion.animate(.snappy(duration: 0.12), reduced: reduceMotion) {
            scroller?.scrollTo(selected, anchor: .center)
        }
    }

    // MARK: - The window's own verbs

    /// One window command, from a key, a menu item or a button.
    private func perform(_ command: WindowCommand) {
        switch command {
        case .go(let place):
            goPlace(place)
        case .map:
            goPlace(.dashboard)
            nav.mapAsked = true
        case .nextView, .previousView:
            let views = WindowPlace.views
            let step = command == .nextView ? 1 : -1
            let at = views.firstIndex(of: nav.spot.place) ?? 0
            goPlace(views[(at + step + views.count) % views.count])
        case .project(let n):
            let tiles = ProjectRailRules.tiles(onBoard: snapshot.board.projects,
                                               waiting: [], working: [],
                                               selected: board.projectFilter)
            if let tile = tiles.first(where: { $0.number == n }) {
                board.soloProjectFilter(tile.name)
            }
        case .allProjects:
            board.clearProjectFilter()
        case .pickProject:
            ProjectRailRules.requestPicker()
        case .back:
            PanelUsage.shared.stamp(.back)
            nav.back()
        case .forward:
            nav.forward()
        case .nextWaiting:
            // On the Dashboard the keyboard moves on to the next card first.
            if dashboardOpen && askBand.next() { return }
            jumpNextWaiting()
        case .needsList:
            if needs.count > 0 { needsShown.toggle() }
        case .find:
            if paletteShown { closeFind() } else { openFind() }
        case .searchView where scoutingShown:
            scoutingSearch += 1
        case .searchView:
            var findsAnything = false
            if case .find = placeBar(for: nav.spot.place).search { findsAnything = true }
            // The Board keeps its own search in a narrow bar too.
            if findsAnything || (nav.toolbarCompact && nav.spot.place != .board) {
                openFind()
            } else {
                searchRequest += 1
            }
        case .column:
            let marked = !columnShown && columnWaiting(at: nav.spot.place)
            nav.toggleColumn(overlay: bands.overlayColumn)
            if marked, columnShown { MissionTabChoice.shared.chiefSide = chiefLanding }
            trackSide()
        case .sidebar:
            nav.toggleSidebar()
        case .bigger, .smaller, .actualSize:
            stepScale(command)
        case .fullScreen:
            mainWindow?.toggleFullScreen(nil)
        case .shortcuts:
            if !paletteShown { keysLegendShown.toggle() }
        case .manualChecks:
            NotificationCenter.default.post(
                name: .panelOpenManualChecks,
                object: ChecksRules.root(LibraryProject.shown(
                    snapshot, scope: board.projectFilter, token: nil).map(\.root),
                    chosen: board.projectFilter))
        case .flags:
            NotificationCenter.default.post(name: .panelOpenFlags, object: nil)
        case .settings:
            NotificationCenter.default.post(name: .panelOpenSettings, object: nil)
        case .refresh:
            refreshPage(nav.spot.place)
        case .mainPress:
            mainPress(for: nav.spot.place)?.action()
        case .copyPath:
            copyChosenPath()
        case .editCard, .save, .sendNotes:
            // A card's own window performs these.
            break
        case .openWindow:
            if page == .reports { LibraryActions(state: library, client: client).openInWindow() }
        case .expandField:
            MessageFieldFocus.shared.expand()
        case .attachFile:
            MessageFieldFocus.shared.attach()
        case .newestMessage:
            ChatNewest.shared.press()
        case .newCard:
            board.openComposer(defaultProject: boardMirror.projectFilter.count == 1
                                   ? boardMirror.projectFilter.first ?? "" : "",
                               defaultRoot: "", offeredTools: snapshot.board.tools)
        case .newTerminal:
            guard offersAdhocTerminal else { return }
            adhocRefusal = ""
            adhocSheetShown = true
            PanelAnalytics.track("new_terminal_opened", ["place": "top_bar"])
        case .closeTerminal:
            askToCloseShownTab()
        case .closeWindow:
            mainWindow?.performClose(nil)
        case .minimise:
            mainWindow?.performMiniaturize(nil)
        case .hide:
            NSApp.hide(nil)
        case .quit:
            NSApp.terminate(nil)
        }
    }

    private var mainWindow: NSWindow? {
        NSApp.windows.first { $0.identifier?.rawValue == "bob-panel" }
    }

    private func stepScale(_ command: WindowCommand) {
        let steps = PanelScale.steps.map(\.percent)
        let now = PanelScale.resolved(client.context.settings.panelScale)
        let at = steps.firstIndex(of: now) ?? 0
        let next: Int
        switch command {
        case .bigger: next = steps[min(at + 1, steps.count - 1)]
        case .smaller: next = steps[max(at - 1, 0)]
        default: next = PanelScale.defaultPercent
        }
        if next != now { Panel.send(action: "set_panel_scale", value: next) }
    }

    /// A press on one of the window's places. A key, a menu item and the
    /// palette stamped the press themselves, so they name no `via`.
    private func goPlace(_ place: WindowPlace, via: PanelVia? = nil) {
        actions.disarm()
        if let via { PanelUsage.shared.stamp(via) }
        switch place {
        case .chief:
            openChiefFromBanner(surface: "rail")
        case .leads:
            let chosen = MissionTabChoice.shared.selected
            let listed = client.snapshot.mission.tabs.contains { $0.id == chosen }
            openMissionTab(listed && missionPlace(for: chosen) == .leads ? chosen : "")
        case .delivery:
            PanelAnalytics.track("delivery_opened", ["surface": via == .chip ? "rail" : "palette"])
            if let tab = ProjectRailRules.deliveryTab(in: client.snapshot.mission) {
                openMissionTab(tab.id)
            } else {
                nav.go(.delivery)
                startTeamAgent(.delivery) { openDelivery() }
            }
        case .support:
            if let tab = ProjectRailRules.supportTab(in: client.snapshot.mission) {
                openMissionTab(tab.id)
            } else {
                startTeamAgent(.support) {
                    nav.agentNotes[.support] = nil
                    Task { @MainActor in
                        let result = await client.supportOpen()
                        guard result.ok else {
                            nav.agentNotes[.support] = result.detail.isEmpty
                                ? WindowBannerRules.supportRefused : result.detail
                            return
                        }
                        let id = result.detail
                        await client.awaitMissionTab(id)
                        openMissionTab(id)
                    }
                }
            }
        case .scout:
            if let tab = ProjectRailRules.scoutTab(in: client.snapshot.mission) {
                // He may have opened with the Chief Agent; the person's first
                // visit is still what turns his daily reading on.
                if AgentSide.visits(.scout, from: nav.spot.place) {
                    startTeamAgent(.scout) { visitScout() }
                }
                openMissionTab(tab.id)
            } else {
                nav.go(.scout)
                startTeamAgent(.scout) { openScout() }
            }
        case .terminals:
            aimTerminals(at: selected)
            nav.go(.terminals)
        case .history:
            history.viewedSent = false
            nav.go(place)
        default:
            nav.go(place)
        }
    }

    /// Open the Delivery Agent; its place says so meanwhile, and a refusal after.
    private func openDelivery() {
        guard !deliveryOpening else { return }
        deliveryOpening = true
        nav.agentNotes[.delivery] = nil
        Task { @MainActor in
            defer { deliveryOpening = false }
            let result = await client.deliveryOpen()
            guard result.ok else {
                nav.agentNotes[.delivery] = result.detail.isEmpty
                    ? DeliveryLead.refusedNote : result.detail
                return
            }
            let id = result.detail
            await client.awaitMissionTab(id)
            if nav.spot.place == .delivery { openMissionTab(id) }
        }
    }

    /// Tell Dark Army the person came to the Scout Agent, who is already open:
    /// nothing is opened, and a refusal has nothing to say.
    private func visitScout() {
        guard !scoutOpening else { return }
        Task { @MainActor in
            if await client.scoutOpen().ok { scouting.refresh() }
        }
    }

    /// Open the Scout Agent's conversation; his place says so meanwhile.
    private func openScout() {
        guard !scoutOpening else { return }
        scoutOpening = true
        nav.agentNotes[.scout] = nil
        Task { @MainActor in
            defer { scoutOpening = false }
            let result = await client.scoutOpen()
            guard result.ok else {
                nav.agentNotes[.scout] = result.detail.isEmpty
                    ? "The Scout Agent could not be opened." : result.detail
                return
            }
            let id = result.detail
            await client.awaitMissionTab(id)
            // His daily reading may just have been switched on.
            scouting.refresh()
            if nav.spot.place == .scout { openMissionTab(id) }
        }
    }

    /// One Lead Agents, Chief Agent, Support Agents or Scout Agent conversation.
    private var missionColumn: some View {
        // The terminal alone, full width: the
        // composer rail beside it is gone (30 Nov
        // 2026) — the terminal is where you type.
        MissionTerminalColumn(
            client: client,
            onInputFocus: { setStripEditing($0); chatTyping = $0 },
            onTerminalFocus: { keys.terminalFocused = $0 },
            onAskHold: { keys.askHeld = $0 },
            answers: { missionAnswers($0) },
            covered: dashboardOpen,
            onChief: { openChiefFromBanner(surface: "column", side: .chat) },
            onRenaming: { keys.tabRenaming = $0 },
            onKeyboard: { keys.tabRowFocused = $0 },
            desk: leadDesk)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    /// Whether the conversation an agent's place was showing has closed.
    /// `MissionTabRules.selection` answers the main Lead then, whose words
    /// and composer would stand under this one's name.
    static func conversationClosed(at place: WindowPlace, chosen: String,
                                   mission: MissionSection) -> Bool {
        guard mission.available else { return false }
        if !chosen.isEmpty, !mission.tabs.contains(where: { $0.id == chosen }) { return true }
        switch place {
        case .chief: return !ProjectRailRules.isChief(chosen, mission: mission)
        case .support: return !ProjectRailRules.isSupport(chosen, mission: mission)
        default: return false
        }
    }

    private var closedOnShow: Bool {
        Self.conversationClosed(at: nav.spot.place, chosen: leadSelected,
                                mission: client.snapshot.mission)
    }

    /// Drawn in place of the conversation, so no composer is on screen and
    /// ⌘W aims at no tab.
    private var closedConversation: some View {
        let place = nav.spot.place
        let lead = place == .leads
        return VStack(spacing: 10) {
            Text("This conversation has closed.")
                .lookFont(.body)
                .foregroundStyle(Look.muted)
            Button(lead ? "Open the main Lead" : "Open \(place.title)") {
                if lead { openMissionTab("") } else { goPlace(place) }
            }
            .buttonStyle(AlarmOutline(color: Theme.accent))
            .clickable()
            .reportsKeyboardFocus()
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
    }

    /// The Delivery Agent's and the Scout Agent's middle.
    private func standingPlace(_ side: AgentSide) -> some View {
        let scout = side == .scout
        return StandingPlace(
            side: side,
            open: scout ? ProjectRailRules.isScout(leadSelected, mission: snapshot.mission)
                : ProjectRailRules.isDelivery(leadSelected, mission: snapshot.mission),
            opening: scout ? scoutOpening : deliveryOpening,
            note: nav.agentNotes[side.place] ?? "",
            onOpen: { startTeamAgent(side.place) { if scout { openScout() } else { openDelivery() } } },
            chat: { missionColumn })
    }

    /// The window's right side: this place's own panel, else the Chief column.
    @ViewBuilder
    private var sideColumn: some View {
        switch AgentSide(nav.spot.place) {
        case .scout:
            AgentSidePanel(side: .scout, page: scouting, searchRequest: scoutingSearch,
                           onSearchFocus: { setStripEditing($0) }) { scoutingList }
        case .delivery:
            AgentSidePanel(side: .delivery) {
                ScrollView { DeliveryStrip(factory: snapshot.factory) }
                    .scrollBounceBehavior(.basedOnSize)
            }
        case nil:
            chiefColumn()
        }
    }

    private func trackSide() {
        guard let side = AgentSide(nav.spot.place) else { return }
        PanelAnalytics.track("agent_side_panel_toggled", [
            "agent": side.rawValue, "open": columnShown, "surface": "mac"])
    }

    private var scoutingList: some View {
        ScoutingPane(client: client, page: scouting,
                     loadKey: scoutingLoadKey, link: client.link,
                     caretElsewhere: { keys.terminalFocused || keys.editing },
                     onInputFocus: { setStripEditing($0) },
                     onSearchChange: { syncKeyFlags() },
                     onOpenCard: { id in
                         if let card = client.snapshot.board.cards
                             .first(where: { $0.id == id }) {
                             board.openEditor(card, client: client)
                         } else {
                             // A card the live board no longer
                             // carries: read it whole.
                             Task { @MainActor in
                                 if let card = await client.boardCard(id) {
                                     board.openEditor(card, client: client)
                                 }
                             }
                         }
                     },
                     onOpenBoard: { goPlace(.board) })
    }

    /// The place a picked agent opens on, decided before the move so the
    /// trail never holds an agent on a place that would send it on: a page
    /// draws no agent, and the terminal places show only a hosted one, on
    /// Terminals. Terminals draws no chat, so a chat asked for there opens
    /// the agent's page.
    static func placeForAgent(from place: WindowPlace, hosted: Bool,
                              chat: Bool = false) -> WindowPlace {
        if place.isTerminalPlace { return hosted && !chat ? .terminals : .board }
        return RailLayout.page(for: place) == nil ? place : .board
    }

    private func missionPlace(for tab: String) -> WindowPlace {
        let mission = client.snapshot.mission
        if ProjectRailRules.isChief(tab, mission: mission) { return .chief }
        if ProjectRailRules.isSupport(tab, mission: mission) { return .support }
        if ProjectRailRules.isScout(tab, mission: mission) { return .scout }
        if ProjectRailRules.isDelivery(tab, mission: mission) { return .delivery }
        return .leads
    }

    /// Back, or the board when there is nowhere to go back to.
    private func goBack() {
        if nav.canBack { nav.back() } else { nav.go(.board) }
    }

    private func prepareNav() {
        nav.isListed = { [client] id in
            let agents = client.snapshot.agents
            // The Agents page opens an abandoned one too.
            return agents.row(session: id) != nil
                || agents.abandoned.contains { $0.sessionId == id }
        }
        nav.isOpen = { [client] place in
            let mission = client.snapshot.mission
            switch place {
            case .chief: return ProjectRailRules.chiefTab(in: mission) != nil
            case .support: return ProjectRailRules.supportTab(in: mission) != nil
            // The Delivery and the Scout Agent's places say themselves that they
            // are closed.
            default: return true
            }
        }
        if nav.moves == 0 { openWhereItBelongs() }
        publishCommandState()
    }

    /// The opening rule (`WindowOpening`): what waits, else where you were.
    private func openWhereItBelongs() {
        guard snapshot.generatedAt != 0 else { return }
        nav.open(at: WindowOpening.place(atLaunch: true, needs: needs.count,
                                         last: nav.spot))
    }

    private func publishCommandState() {
        let projects = ProjectRailRules.tiles(onBoard: snapshot.board.projects,
                                              waiting: [], working: [],
                                              selected: [])
        nav.commandState = WindowCommandState(
            needs: needs.count, canBack: nav.canBack, canForward: nav.canForward,
            projects: projects.map(\.name), canNewTerminal: offersAdhocTerminal,
            pageKeys: Self.keyedPages.contains(nav.spot.place) || scoutingShown,
            boardKeys: RailLayout.boardOnShow(nav.spot),
            pathless: nav.spot.place != .library,
            pageCovered: pageCovered || (scoutingShown && chatTyping),
            closableTab: closableTab, messageField: MessageFieldFocus.shared.active,
            newestMessage: ChatNewest.shared.can)
    }

    /// Everything that follows a move, however it was made.
    private func placeChanged(from old: WindowSpot, to now: WindowSpot) {
        if old.place != now.place {
            if now.place == .board {
                PanelAnalytics.track("board_viewed", ["layout": board.drawnLayout])
            }
            if old.place == .board { board.shipOpen = false }
            if old.place.isTerminalPlace != now.place.isTerminalPlace {
                PanelAnalytics.track("terminals_toggled", ["open": terminalsOpen])
            }
            if old.place == .history {
                history.findingOpen = ""
                history.viewedSent = false
            }
            if now.place == .history { turnHistory(to: boardMirror.projectFilter) }
        }
        needsShown = false
        closeFind(restore: false)
        if old.place != now.place {
            nav.agentNotes = [:]
            if let tab = Self.missionTab(at: now.place, chosen: MissionTabChoice.shared.selected,
                                         lastLead: lastLeadTab,
                                         mission: client.snapshot.mission) {
                MissionTabChoice.shared.selected = tab
            }
        }
        syncKeyFlags()
        publishCommandState()
    }

    /// Fold or unfold the project shelf. The disclosure chevron is the one
    /// caller allowed to also pop a drill-in or clear a filter — those are
    /// "I am leaving this surface" gestures. Expanding an attention row
    /// only writes `showProjects`, so a search or an open project survives.
    private func setProjectsVisible(_ visible: Bool) {
        if !visible {
            if drilled != nil { popDrill() }
            if !filter.isEmpty {
                filter = ""
                filterFocused = false
            }
        }
        foldProjects(visible)
    }

    private func foldProjects(_ visible: Bool) {
        guard showProjects != visible else {
            syncKeyFlags()
            return
        }
        Motion.animate(.snappy(duration: 0.18), reduced: reduceMotion) {
            showProjects = visible
        }
        syncKeyFlags()
        Trace.log("projects \(visible ? "shown" : "hidden")")
    }

    /// Escape reads these, not the view tree. Keep them in lockstep with
    /// what is actually on screen.
    private func syncKeyFlags() {
        keys.filterActive = !filter.isEmpty || (page == .reports && library.narrowed)
            || (scoutingShown && !scouting.search.text.isEmpty)
            || (page == .autopilot && !autopilot.search.text.isEmpty)
        keys.listOpen = needsShown
        keys.drilledIn = tab.showsFleet && drilled != nil && projectsVisible
        keys.detailOpen = tab.showsFleet && !terminalsOpen && selected != nil
        keys.detailTabsShown = shownTabs
    }

    /// The intents of the tabs the agent on show offers.
    private var shownTabs: [TriageIntent] {
        shownDetail()?.tabs.map(AgentPaneBar.intent) ?? []
    }

    /// The agent whose page is on show, its tabs and the memory it reads, else
    /// nil — where ⌥⌘1 to ⌥⌘4 have nothing to switch. The Terminals view
    /// draws terminals, not pages.
    private func shownDetail() -> (session: String, memory: DetailMemory, tabs: [DetailTab])? {
        guard !terminalsOpen else { return nil }
        guard let row = detailRow else { return nil }
        return (row.agent.sessionId, detailMemory, tabs(of: row.agent))
    }

    private func tabs(of agent: Agent) -> [DetailTab] {
        AgentPaneBar.tabs(agent, carded: client.snapshot.board.card(forSession: agent.sessionId) != nil)
    }

    /// Leave History the way Back does.
    private func leaveHistory() {
        history.findingOpen = ""
        history.viewedSent = false
        goBack()
    }

    /// Escape's last rung: Back, after the page on show tidies itself.
    private func leavePlace() {
        // The ticks go before the page does.
        if scoutingShown, scouting.escape() { return }
        switch page {
        case .history: leaveHistory()
        default: nav.escapeBack()
        }
    }

    /// The key that reloads the Scouting page: Refresh, and the board's page
    /// cards moving (a scout run starting, finishing or being refused), so the
    /// list is read again without a poll while nothing is being read.
    private var scoutingLoadKey: String {
        let cards = client.snapshot.board.cards
            .filter { $0.isScout && $0.prompt.hasPrefix("Scouting page: ") }
            .map { "\($0.id):\($0.column):\($0.linkState):\($0.dispatchError.isEmpty)" }
        // His round ending is when a new day's ideas are on the list.
        let tab = ProjectRailRules.scoutTab(in: client.snapshot.mission)?.sessionId ?? ""
        let his = client.snapshot.agents.row(session: tab)?.1 ?? ""
        return "\(his)\u{1}" + cards.sorted().joined(separator: "\u{1}")
    }

    /// The Library's page.
    private func library(scope: Set<String>) -> some View {
        LibraryView(
            state: library, client: client, scope: scope,
            onOpenCard: { card in board.openEditor(card, client: client) },
            onShowOnBoard: { card in showCard(card: card) },
            onOpenBoard: { goPlace(.board) },
            onScout: { scoutAQuestion() },
            onTerminals: { goPlace(.terminals) },
            onLessons: { openLessons() },
            onEditing: { setStripEditing($0) },
            onSearchChange: { syncKeyFlags() })
    }

    /// The Autopilot page.
    private func autopilotPage(scope: Set<String>) -> some View {
        AutopilotPane(
            client: client, page: autopilot, needs: needs.items, scope: scope,
            onOpenCard: { openCard(id: $0) },
            onOpenItem: { open(item: $0) },
            onLeads: { goPlace(.leads) },
            onEditing: { setStripEditing($0) },
            onHold: { holds in
                keys.controlFocused = holds || askBand.holding
                    || boardMirror.switcherFocused != nil
            },
            onSearchChange: { syncKeyFlags() })
    }

    private var autopilotActions: AutopilotActions {
        AutopilotActions(page: autopilot, client: client, needs: needs.items,
                         openCard: { openCard(id: $0) })
    }

    private func openLessons() {
        autopilot.lessonsShown = true
        goPlace(.autopilot)
    }

    /// A card's window; one the live board no longer carries is read whole.
    private func openCard(id: String) {
        if let card = client.snapshot.board.cards.first(where: { $0.id == id }) {
            board.openEditor(card, client: client)
            return
        }
        Task { @MainActor in
            if let card = await client.boardCard(id) { board.openEditor(card, client: client) }
        }
    }

    /// The composer with *Scout* chosen.
    private func scoutAQuestion() {
        perform(.newCard)
        if board.editing == BoardState.newCard { board.editor.draft.kind = "scout" }
    }

    /// The board, covered by History or a detail and narrowed on Comm.
    /// Split out of `body` so that expression still type-checks.
    private var widePane: some View {
        BoardBeside(beside: agentBesideBoard, dragged: agentPaneWidth) {
            BoardView(client: client, state: board,
                      onStartProject: startProjectPress,
                      onSetLimit: { root, rung in
                          Panel.send(action: "set_board_parallel_root",
                                     value: ["root": root, "limit": rung])
                      },
                      onSetIsolation: { root, on in
                          Panel.send(action: "set_board_isolation_root",
                                     value: ["root": root, "enabled": on])
                      },
                      onOpenGoal: { id in
                          autopilot.selected = id
                          goPlace(.autopilot, via: .chip)
                      })
                // Compared by identity, so a client frame that rebuilds this
                // view does not re-run the board (`BoardView`'s `==`).
                .equatable()
                // Settings ▸ Board ▸ Show the board as lines, carried to the state the
                // board observes: the board does not observe the client.
                .onChange(of: client.context.settings.boardCompact, initial: true) { _, on in
                    if board.compactCards != on { board.compactCards = on }
                }
                // Settings ▸ Board ▸ Show cards in epics, carried the same way.
                .onChange(of: client.context.settings.boardShowEpics, initial: true) { _, on in
                    board.setShowsEpics(on)
                }
                // And the order inside each column.
                .onChange(of: client.context.settings.boardSort, initial: true) { _, name in
                    board.setSort(BoardSort.named(name))
                }
                .onChange(of: client.context.settings.boardSortTurned, initial: true) { _, on in
                    board.setSortTurned(on)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .opacity(boardCovered ? 0 : 1)
                .allowsHitTesting(!boardCovered)
                .accessibilityHidden(boardCovered)
                // Under the dashboard too: a covered card's hand would fight
                // the dashboard's own over the same pixels.
                .cursorAffordances(!boardCovered && !dashboardOpen)
                // Out of the focus chain too, and claiming nothing: Return
                // and Space must never press a verb on a covered board.
                .environment(\.keyboardClaimsSuppressed, boardCovered)
                .besideSlot(.board)
            if case .history = workspacePane {
                // The whole width: no rail, no column.
                historyPage
            }
            if case .agents = workspacePane { agentsPage }
            if case .testMachines = workspacePane { TestMachinesPage(client: client) }
            if case .costs = workspacePane {
                CostsPage(client: client,
                          onOpenCard: { openCard(id: $0) },
                          onHistory: { goPlace(.history) })
            }
            if case .reports = workspacePane {
                library(scope: boardMirror.projectFilter)
            }
            if case .autopilot = workspacePane {
                autopilotPage(scope: boardMirror.projectFilter)
            }
            if case .terminals = workspacePane {
                TerminalsPane(entries: scopedTerminalEntries,
                              session: $terminalsSession,
                              showGit: $terminalsShowGit,
                              missionShown: terminalsMission,
                              scope: boardMirror.projectFilter,
                              tabDesk: sessionDesk,
                              tabItem: { tabItem($0) },
                              daemonRefusal: sessionRefusal,
                              onNewTerminal: offersAdhocTerminal
                                  ? { openNewTerminalFromTabs() } : nil,
                              onTabAction: { tabAction($0, $1) },
                              onTabRename: { renameTab($0, to: $1) },
                              onTabConfirm: { confirmTabClose($0) },
                              onTabRetry: { askClose($0, byKey: false) },
                              onTabRenaming: { tabRenaming($0) },
                              onTabKeyboard: { keys.tabRowFocused = $0 },
                              arrival: $adhocArrival,
                              gitRoots: ProjectRailRules.gitRootsInScope(
                                  snapshot.board.openProjectRoots,
                                  selected: boardMirror.projectFilter),
                              client: client,
                              windowed: windowedTerminals,
                              onShowProject: {
                                  NotificationCenter.default.post(
                                      name: .panelOpenSettings,
                                      object: SettingsSectionID.projects.rawValue)
                              },
                              mission: {
                                  if let side = AgentSide(nav.spot.place) {
                                      standingPlace(side)
                                  } else {
                                      // Wrapped once, so moving between Leads
                                      // and his page rebuilds no conversation.
                                      ChiefMiddlePage(
                                          client: client, place: nav.spot.place,
                                          covered: dashboardOpen,
                                          hasOwnQuestion: chiefOwnQuestionShown,
                                          onOpenChief: {
                                              openChiefFromBanner(surface: "column", side: .chat)
                                          },
                                          onShowNow: { await showChiefHeld($0) },
                                          asks: { chiefQueueList },
                                          content: {
                                              if closedOnShow {
                                                  closedConversation
                                              } else {
                                                  missionColumn
                                              }
                                          })
                                  }
                              }) { sid in
                    if let row = liveRows.first(where: { $0.agent.sessionId == sid }) {
                        hostedTerminal(row.agent)
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                // The flags follow what the view shows: its Lead Agents
                // group and its git switch draw no agent detail.
                .onChange(of: terminalsMission) { _, _ in syncKeyFlags() }
                .onChange(of: terminalsShowGit) { _, _ in syncKeyFlags() }
                // A closed terminal window puts its tab back and shows it.
                .onChange(of: terminalWindows.returned) { _, now in
                    if let now { terminalsSession = now }
                }
                // A row picked in the rail while the view is up is a request
                // for that row's terminal, when Dark Army hosts it; a row it
                // does not host closes the view so the row's detail shows.
                .onChange(of: selected) { _, now in routeTerminals(to: now) }
            }
            if let row = detailRow {
                agentDetail(row)
                    .besideSlot(.agent)
            }
            if agentBesideBoard {
                BoardBesideDivider(width: $agentPaneWidth, measure: besideMeasure)
                    .besideSlot(.divider)
            }
            if checklistCentred, case .board = workspacePane {
                // B5: while no folder of the person's own is enrolled, the
                // first-run checklist is the wide pane — centred, in place of
                // a board that could not file a card anywhere, so the board's
                // `+ New card` empty state is held back until it can.
                ScrollView(.vertical) {
                    checklistView(centred: true)
                        .frame(maxWidth: FirstRunChecklist.centredWidth)
                        .padding(.vertical, 48)
                        .frame(maxWidth: .infinity)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Theme.bg)
            }
        }
        .onGeometryChange(for: CGFloat.self) { proxy in
            proxy.size.width
        } action: { width in
            besideMeasure.width = width
            let fits = WindowLayout.agentPlacement(place: .board, content: width) == .beside
            if fits != boardFits { boardFits = fits }
        }
    }

    /// Every live hosted session as a Terminals tab. `liveRows` already holds
    /// no Team agent; `TerminalTabs.entries` drops them itself as well,
    /// because the iPhone hands that function raw rows.
    private var terminalEntries: [TerminalTabs.Entry] {
        TerminalTabs.entries(
            liveRows.filter { $0.agent.ownTerminal }.map { row in
                TerminalTabs.Entry(sessionId: row.agent.sessionId,
                                   project: row.agent.project,
                                   cardTitle: row.agent.cardTitle,
                                   nickname: row.agent.nickname,
                                   bucket: row.category.rawValue,
                                   startedAt: row.agent.startedAt,
                                   originBy: row.agent.originBy,
                                   waitingReason: row.agent.waitingReason)
            },
            mission: snapshot.mission.sessionId,
            tabs: snapshot.mission.tabs.map(\.sessionId))
    }

    /// The terminals the rail's project choice lets the Terminals view list
    /// (`ProjectRailRules.terminalsInScope`).
    private var scopedTerminalEntries: [TerminalTabs.Entry] {
        ProjectRailRules.terminalsInScope(terminalEntries, selected: boardMirror.projectFilter)
            .filter { !terminalWindows.sessions.contains($0.sessionId) }
    }

    /// How many of them stand in windows of their own.
    private var windowedTerminals: Int {
        guard !terminalWindows.sessions.isEmpty else { return 0 }
        return ProjectRailRules.terminalsInScope(terminalEntries,
                                                 selected: boardMirror.projectFilter)
            .filter { terminalWindows.sessions.contains($0.sessionId) }.count
    }

    /// One session's terminal, right under the tabs.
    private func hostedTerminal(_ agent: Agent) -> some View {
        TerminalPane(agent: agent, client: client, name: tabName(agent.sessionId), asks: true,
                     onInputFocus: setStripEditing,
                     onTerminalFocus: { keys.terminalFocused = $0 },
                     onAskHold: { keys.askHeld = $0 },
                     onClose: { askClose(agent.sessionId, byKey: false) },
                     onReport: { nav.openAgent(agent.id, on: .board) })
    }

    // MARK: - Terminal tabs

    private func tabName(_ sessionId: String) -> String { tabNames[sessionId] ?? "" }

    private func tabWho(_ entry: TerminalTabs.Entry) -> String {
        TerminalTabWords.who(custom: tabName(entry.sessionId), nickname: entry.nickname,
                             title: entry.title)
    }

    /// One agent's tab, from the daemon's row and this Mac's name for it.
    private func tabItem(_ entry: TerminalTabs.Entry) -> TerminalTabItem {
        let sid = entry.sessionId
        let agent = liveRows.first { $0.agent.sessionId == sid }?.agent
        let custom = tabName(sid)
        let busy = agent.map { actions.isWrappingUp($0) || actions.isStopping($0) } ?? false
        let card = client.snapshot.board.card(forSession: sid)
        return TerminalTabItem(
            id: sid,
            slug: agent.map(Cast.character(for:))
                ?? Cast.character(forNickname: entry.nickname),
            face: entry.state == .waiting ? .needsYou
                : entry.state == .working ? .working : .quiet,
            mark: entry.mark,
            monogram: entry.project.isEmpty ? "" : ProjectRailRules.monogram(entry.project),
            label: TerminalTabWords.label(custom: custom, nickname: entry.nickname,
                                          title: entry.title),
            who: tabWho(entry),
            spoken: TerminalTabs.spoken(entry, selected: false),
            busy: busy,
            menu: TerminalTabMenu.items(hasCard: card != nil, renamed: !custom.isEmpty))
    }

    /// The row read again by session id: nil once it is gone.
    private func closeFacts(_ sessionId: String) -> TerminalCloseFacts? {
        guard let entry = terminalEntries.first(where: { $0.sessionId == sessionId }),
              let row = liveRows.first(where: { $0.agent.sessionId == sessionId })
        else { return nil }
        return TerminalCloseFacts(
            agent: row.agent,
            card: TerminalCloseRule.card(for: sessionId, on: client.snapshot.board),
            permissionOpen: client.snapshot.permissions.contains { $0.sessionId == sessionId },
            name: tabWho(entry),
            busy: actions.isWrappingUp(row.agent) || actions.isStopping(row.agent))
    }

    private func askClose(_ sessionId: String, byKey: Bool) {
        sessionDesk.press(sessionId, byKey: byKey, facts: closeFacts(sessionId))
    }

    private func confirmTabClose(_ question: TerminalTabQuestion) {
        let name = closeFacts(question.tabId)?.name ?? question.name
        sessionDesk.confirm(question, name: name,
                            read: { closeFacts(question.tabId) }) { agent, ask in
            if question.byKey { PanelUsage.shared.stamp(.key) }
            if case .stop = ask {
                actions.stopNow(agent, client: client)
            } else {
                actions.closeTerminal(agent, client: client)
            }
        }
    }

    private func tabAction(_ sessionId: String, _ action: TerminalTabMenu.Action) {
        switch action {
        case .openAgent:
            guard let row = liveRows.first(where: { $0.agent.sessionId == sessionId }) else {
                return
            }
            nav.openAgent(row.agent.id, on: .board)
        case .openCard:
            if let card = client.snapshot.board.card(forSession: sessionId) {
                board.openEditor(card, client: client)
            }
        case .newWindow:
            if let refused = terminalWindows.open(sessionId, client: client) {
                sessionDesk.refusal = TerminalTabRefusal(id: sessionId, words: refused)
            }
        case .close:
            askClose(sessionId, byKey: false)
        default:
            break
        }
    }

    private func renameTab(_ sessionId: String, to typed: String) {
        var names = tabNames
        let usual = terminalEntries.first { $0.sessionId == sessionId }.map {
            TerminalTabWords.who(custom: "", nickname: $0.nickname, title: $0.title)
        } ?? ""
        let name = TerminalTabNames.chosen(typed, default: usual)
        if name.isEmpty {
            names.removeValue(forKey: sessionId)
        } else {
            names[sessionId] = name
        }
        let link = client.link
        var live = client.snapshot.generatedAt != 0 && link != .connecting
        if case .silent = link { live = false }
        names = TerminalTabNames.pruned(names, listed: Set(terminalEntries.map(\.sessionId)),
                                        pictureLive: live)
        tabNames = names
        PanelPlacement.saveTerminalTabNames(names)
    }

    private func tabRenaming(_ on: Bool) {
        keys.tabRenaming = on
        setStripEditing(on)
    }

    /// The daemon's refusal of a close or stop this row asked for.
    private var sessionRefusal: TerminalTabRefusal? {
        for (id, name) in sessionDesk.closedHere.sorted(by: { $0.key < $1.key }) {
            guard let words = actions.refusals[id] else { continue }
            let move = RefusalRecovery.move(verb: "close_terminal",
                                            refusal: actions.refusalCodes[id] ?? "",
                                            attempt: 0)
            return TerminalTabRefusal(id: id, words: "\(name): \(words)",
                                      retry: move == .offerRetry)
        }
        return nil
    }

    /// The row's +: today's sheet. No `place`: the daemon knows the top
    /// bar's alone.
    private func openNewTerminalFromTabs() {
        guard offersAdhocTerminal else { return }
        adhocRefusal = ""
        adhocSheetShown = true
        PanelAnalytics.track("new_terminal_opened")
    }

    /// Whether the Terminals view shows a tab ⇧⌘W and ⌘W can ask about.
    private var closableTab: Bool {
        guard terminalsOpen, !terminalsShowGit else { return false }
        if terminalsMission {
            let mission = client.snapshot.mission
            guard !closedOnShow else { return false }
            let id = MissionTabRules.selection(leadSelected, tabs: mission.tabs)
            return !id.isEmpty && !mission.tabs.contains { $0.id == id && ($0.chief || $0.delivery) }
        }
        guard let sid = shownTerminal, let facts = closeFacts(sid), !facts.busy else {
            return false
        }
        if case .refuse = facts.ask { return false }
        return true
    }

    private var shownTerminal: String? {
        TerminalsScope.session(selected: terminalsSession, in: scopedTerminalEntries)
    }

    private func askToCloseShownTab() {
        guard terminalsOpen, !terminalsShowGit,
              sessionDesk.question == nil, leadDesk.question == nil,
              // A question over a rename field would not show.
              sessionDesk.renaming == nil, leadDesk.renaming == nil else { return }
        if terminalsMission {
            guard !closedOnShow else { return }
            leadDesk.requestCloseByKey()
        } else if let sid = shownTerminal {
            askClose(sid, byKey: true)
        }
    }

    private var leadShowsChat: Bool {
        CommChat.showsChat(preference: client.context.settings.commChat, phone: false,
                           flipped: leadFlipped)
    }

    private func showLeadChat(_ chat: Bool) {
        guard chat != leadShowsChat else { return }
        CommFocusGesture.arm()
        MissionTabChoice.shared.flipped.toggle()
    }

    /// Show one of Lead, Support or Chief Agent's conversations when `tab`
    /// names one, or go back when it names none.
    private func pressSupport(_ tab: String?) {
        guard let tab else {
            goBack()
            return
        }
        openMissionTab(tab)
    }

    /// Show one Lead Agents conversation (a tab id, `""` for the main one)
    /// and never close anything.
    private func openMissionTab(_ id: String) {
        CommFocusGesture.arm()
        // The place first: chosen first, the sidebar's row would follow the
        // tab with no step on the trail, and Back could not return here.
        nav.go(missionPlace(for: id))
        MissionTabChoice.shared.selected = id
    }

    /// The conversation to show on arriving at an agent's place with another
    /// place's tab still chosen (Back and forward); nil leaves the choice.
    static func missionTab(at place: WindowPlace, chosen: String, lastLead: String,
                           mission: MissionSection) -> String? {
        let isChief = ProjectRailRules.isChief(chosen, mission: mission)
        let isSupport = ProjectRailRules.isSupport(chosen, mission: mission)
        let isScout = ProjectRailRules.isScout(chosen, mission: mission)
        let isDelivery = ProjectRailRules.isDelivery(chosen, mission: mission)
        switch place {
        case .chief:
            return isChief ? nil : ProjectRailRules.chiefTab(in: mission)?.id
        case .delivery:
            return isDelivery ? nil : ProjectRailRules.deliveryTab(in: mission)?.id
        case .support:
            return isSupport ? nil : ProjectRailRules.supportTab(in: mission)?.id
        case .scout:
            return isScout ? nil : ProjectRailRules.scoutTab(in: mission)?.id
        case .leads:
            guard isChief || isSupport || isDelivery || isScout else { return nil }
            // Closed meanwhile, it is said to be (`conversationClosed`).
            return lastLead
        default:
            return nil
        }
    }

    /// The person's question queue (`mission.chief_asks`), in the daemon's
    /// order, under his own question. Every answer goes through `AskPresses`;
    /// the daemon delivers it to whoever asked.
    private var chiefQueueList: some View {
        ChiefQueueList(
            asks: snapshot.mission.chiefAsks,
            snoozeChoices: snapshot.mission.chiefQueueSnoozeChoices,
            known: client.link == .live,
            onSnooze: { ask, choice in
                let result = await client.chiefQueueSnooze(id: ask.id, choice: choice)
                return result.ok ? "" : result.detail
            },
            onDismiss: { ask in
                PanelAnalytics.track("chief_ask_answered", ["via": "dismiss"])
                let result = await client.chiefAskDismiss(ask.id)
                return result.ok ? "" : result.detail
            },
            onChat: { ask in
                PanelAnalytics.track("chief_ask_answered", ["via": "chat"])
                openChiefConversation(prefill: ChiefAsks.prefix(ask)) {
                    Task { @MainActor in _ = await client.chiefAskDismiss(ask.id) }
                }
            },
            cardIds: Set(snapshot.board.cards.map(\.id)),
            onOpenCard: { id in
                if let card = snapshot.board.cards.first(where: { $0.id == id }) {
                    board.openEditor(card, client: client)
                }
            })
    }

    /// The rail tile's press, from the Chief tab, with the composer prefilled
    /// above any unsent draft. `opened` runs once the words are in his
    /// composer: on a refusal the question stays in the queue.
    private func openChiefConversation(prefill: String, opened: @escaping () -> Void) {
        // The words land in his chat, so the middle shows the chat, whatever
        // the terminal switch was left on.
        MissionTabChoice.shared.chiefSide = .chat
        MissionTabChoice.shared.flipped = ChiefPlacement.flippedForChat(
            preference: client.context.settings.commChat)
        if let tab = ProjectRailRules.chiefTab(in: client.snapshot.mission) {
            CommDrafts.restore(tab.sessionId, prefill)
            pressSupport(tab.id)
            opened()
            return
        }
        startTeamAgent(.chief) {
            Task { @MainActor in
                let result = await client.chiefOpen()
                guard result.ok else { return }
                let id = result.detail
                await client.awaitMissionTab(id)
                if let tab = client.snapshot.mission.tabs.first(where: { $0.id == id }) {
                    CommDrafts.restore(tab.sessionId, prefill)
                    opened()
                }
                pressSupport(id)
            }
        }
    }

    /// The Chief Agent's banner pressed: his conversation shows, opened first
    /// when none is alive — the rail tile's verb, from the right panel.
    /// `side` nil leaves the side last picked.
    private func openChiefFromBanner(surface: String = "banner", side: ChiefSide? = nil) {
        PanelAnalytics.track("chief_opened", ["surface": surface])
        if let side { MissionTabChoice.shared.chiefSide = side }
        if let tab = ProjectRailRules.chiefTab(in: client.snapshot.mission) {
            pressSupport(tab.id)
            return
        }
        startTeamAgent(.chief) {
            nav.agentNotes[.chief] = nil
            Task { @MainActor in
                let result = await client.chiefOpen()
                guard result.ok else {
                    nav.agentNotes[.chief] = result.detail.isEmpty
                        ? ChiefAgent.refusedNote : result.detail
                    return
                }
                let id = result.detail
                await client.awaitMissionTab(id)
                pressSupport(id)
            }
        }
    }

    /// A person's first start of a team agent says what it will do first.
    private func startTeamAgent(_ place: WindowPlace, _ start: @escaping () -> Void) {
        firstVisit.start(place, opened: client.snapshot.mission.opened, start)
    }

    /// Turn Terminals and History to the rail's choice
    /// (`ProjectRailRules.follow`); the Library narrows itself by the choice.
    private func followRail(_ chosen: Set<String>) {
        let follow = ProjectRailRules.follow(
            selected: chosen,
            projects: snapshot.board.projects,
            terminalProjects: TerminalTabs.projects(terminalEntries).map(\.name))
        // Any project choice leaves Lead Agents' terminals for the
        // projects' own.
        if terminalsMission { nav.go(.terminals) }
        if let root = follow.historyRoot, root != client.historyRoot {
            client.historyRoot = root
            history.findingOpen = ""
        }
    }

    /// History answers for one project or for all of them.
    private func turnHistory(to chosen: Set<String>) {
        let root = ProjectRailRules.follow(selected: chosen, projects: snapshot.board.projects,
                                           terminalProjects: []).historyRoot
        if let root, root != client.historyRoot { client.historyRoot = root }
    }

    private var historyPage: some View {
        HistoryView(client: client, feed: client.historyFeed, page: history,
                    link: client.link,
                    onFinding: historyFinding,
                    onOpenCard: { id in historyCard(id) { board.openEditor($0, client: client) } },
                    onShowCard: { id in historyCard(id) { showCard(card: $0) } },
                    onProject: { root in historyProject(root) { name in
                        if boardMirror.projectFilter == [name] { board.clearProjectFilter() }
                        else { board.soloProjectFilter(name) }
                    } },
                    onProjectBoard: { root in historyProject(root) { name in
                        board.soloProjectFilter(name)
                        goPlace(.board)
                    } })
            .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func historyCard(_ id: String, then: (BoardCard) -> Void) {
        client.snapshot.board.cards.first { $0.id == id }.map(then)
    }

    private func historyProject(_ root: String, then: (String) -> Void) {
        client.snapshot.board.projects.first { $0.root == root }.map { then($0.name) }
    }

    /// Show a picked row's terminal in the open Terminals view. Picking it
    /// already chose the place (`placeForAgent`), so this only aims and never
    /// moves the window: it also runs when Back arrives. Run on a change of
    /// `selected`, and by a Jump directly: a Jump to the row that is already
    /// selected changes nothing, and on `onChange` alone it left another
    /// session's terminal on screen.
    private func routeTerminals(to now: String?) {
        guard terminalsOpen else { return }
        aimTerminals(at: now)
    }

    private func aimTerminals(at id: String?) {
        guard let id, let entry = terminalEntries.first(where: { $0.sessionId == id })
        else { return }
        adhocArrival = nil
        if terminalWindows.holds(entry.sessionId) {
            terminalWindows.show(entry.sessionId)
        } else {
            terminalsSession = entry.sessionId
        }
    }

    /// One agent's page in the board's place: the selected row's.
    @ViewBuilder
    private func agentDetail(_ row: SectionRow) -> some View {
                let bound = client.snapshot.board
                    .card(forSession: row.agent.sessionId)
                let flaggedCard = client.snapshot.board
                    .manualCheckCard(forSession: row.agent.sessionId)
                AgentDetailPane(
                    agent: row.agent,
                    category: row.category,
                    card: card(for: row.agent),
                    prompt: prompt(for: row.agent),
                    actions: actions,
                    client: client,
                    memory: detailMemory,
                    onJump: {
                        followProject(of: row.agent)
                        actions.jump(row.agent, client: client)
                    },
                    onShowCard: bound == nil ? nil
                        : {
                            followProject(of: row.agent)
                            showCard(session: row.agent.sessionId)
                        },
                    boardCard: bound,
                    manualCheckCard: flaggedCard,
                    onOpenManualCheck: flaggedCard.map { flagged in
                        if flagged.manualCheckPath.isEmpty {
                            return { showCard(card: flagged) }
                        }
                        let path = flagged.manualCheckPath
                        return { board.onOpenManualCheck?(path) }
                    },
                    onBack: {
                        PanelUsage.shared.stamp(.back)
                        deselect()
                    },
                    backTitle: backTitle,
                    toolbarOwned: !agentBesideBoard,
                    collaborationHelper: collaborationHelper,
                    onCollaborationSession: { provider, sid, helper in
                        showCollaboration(provider: provider, session: sid, helper: helper)
                    },
                    onCollaborationCard: { showCard(card: $0) },
                    onReplyFocus: setStripEditing,
                    onInputFocus: setStripEditing,
                    onTerminalFocus: { keys.terminalFocused = $0 },
                    onAskHold: { keys.askHeld = $0 },
                    terminalRequest: terminalRequest?.agentId == row.agent.id
                        ? terminalRequest?.seq : nil)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    /// Everything `PanelUsage` derives the screen from, as one value to watch.
    private var usageKey: String {
        "\(dashboardOpen)|\(workspacePane)|\(terminalsMission)|\(terminalsShowGit)|\(tab.rawValue)|\(columnShown)|\(scoutingShown)|\(leadSide)|\(onHisPage)"
    }

    private func reportUsage() {
        PanelUsage.shared.navigation(
            dashboardOpen: dashboardOpen, pane: workspacePane,
            terminalsMission: terminalsMission, terminalsGit: terminalsShowGit,
            railTab: tab.rawValue, railHidden: !columnShown,
            scout: scoutingShown,
            chiefQueuePage: onHisPage && leadSide == .queue,
            chiefQueueRail: AgentSide(nav.spot.place) == nil && !onHisPage && leadSide == .queue)
    }

    /// The one place the wide pane is decided. History covers the board
    /// the way a selected agent's detail does.
    private var workspacePane: RailLayout.LeftPane {
        RailLayout.pane(for: nav.spot)
    }

    /// The back button's words: where Back leads.
    private var backTitle: String {
        nav.trail.backStack.last?.place.title ?? WindowPlace.board.title
    }

    /// Lead Agents' terminals are on screen, under no cover.
    private var missionOnScreen: Bool {
        ChiefPlacement.missionOnScreen(pane: workspacePane, missionShown: terminalsMission,
                                       dashboardOpen: dashboardOpen)
    }

    /// A tucked page: its controls in a column at the wide pane's left
    /// edge, its content beside them. The whole page lives in the wide
    /// pane, so the rail on the right keeps whatever tab it was showing.
    private func pageWithColumn<Column: View, Pane: View>(
        @ViewBuilder _ column: () -> Column,
        @ViewBuilder pane: () -> Pane) -> some View {
        HStack(spacing: 0) {
            column()
                .frame(width: PanelMetrics.pageColumn)
                .frame(maxHeight: .infinity, alignment: .top)
                .background(Theme.bg)
            Rectangle()
                .fill(Theme.rule)
                .frame(width: 1)
            pane()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
    }

    /// An open agent stands beside the Board: the Board stays in reach.
    private var agentBesideBoard: Bool {
        boardFits && nav.spot.place == .board && !checklistCentred && detailRow != nil
    }

    private var boardCovered: Bool {
        // The centred first-run checklist stands in the board's place (B5).
        if checklistCentred { return true }
        switch workspacePane {
        case .detail: return !agentBesideBoard
        case .history: return true
        case .reports, .autopilot, .terminals, .agents, .testMachines, .costs: return true
        case .board: return false
        }
    }

    /// The row the wide pane draws large, or `nil` for the board: the
    /// `workspacePane` answer resolved against the rows actually
    /// listed, so a selection the snapshot no longer carries falls back to
    /// the board rather than an empty pane.
    private var detailRow: SectionRow? {
        guard case .detail(let id) = workspacePane else { return nil }
        // The list the keys walk is one project's; an agent opened from the
        // Dashboard, the list or Find anything may belong to another.
        return processRows.first { $0.id == id } ?? openableRow(id)
    }

    private func openableRow(_ id: String) -> SectionRow? {
        focusableRow(id)
    }

    /// Close the selected agent's detail and bring the board back — the one
    /// thing a second click on the row, Escape and `‹ Board` all do.
    private func deselect() {
        actions.disarm()
        selected = nil
        expanded = nil
        focusedRow = nil
        // A person closed the detail: nothing may reopen it by itself, and
        // a card hold set *before* this press has been acted on.
        aimPendingSinceShown = false
        revealedForCard = false
    }

    private func selectTab(_ tab: ProjectTab) {
        // Against what is *drawn*, not what is stored: `selectedTab` starts
        // nil while `resolvedTab` falls back to the first tab, so a first
        // click on the already-highlighted tab would otherwise pass this
        // test and throw away the detail the person is reading.
        if resolvedTab != tab {
            Trace.log("tab \(tab.title)")
            // A press on a project is not a prune. Without this, the
            // `visibleRows` change the tab swap causes looks to
            // `reaimAfterListChange` like the read row vanishing, and
            // `selectTopAttentionIfNeeded()` would open a stranger's detail
            // over the board. Asked for a project, land on that project.
            //
            // The banner's own route (`show(_ row:)`) assigns `selectedTab`
            // directly and must never come through here: it sets `selected`
            // immediately after, and this would eat the row it asked for.
            deselect()
        }
        selectedTab = tab
        if drilled != nil { popDrill() }
    }

    private func drill(_ target: DrillTarget, selecting id: String? = nil) {
        switch target {
        case .project(let name):
            Trace.log("drill \(name.isEmpty ? "Other" : name)")
        }
        if let id { selected = id }
        Motion.animate(.snappy(duration: 0.18), reduced: reduceMotion) {
            drilled = target
        }
        // Same block as the write — a one-event lag would make Escape hide
        // the panel instead of popping the drill-in.
        syncKeyFlags()
    }

    /// Which list a grid card belongs to — the *tab* the card is drawn on.
    private func drillTarget(for tab: ProjectTab?) -> DrillTarget? {
        switch tab {
        case .project(let name): return .project(name)
        case nil: return nil
        }
    }

    /// A click on a grid card is the whole gesture, not half of one: it drills
    /// into the list the card belongs to and opens that row. The card used to
    /// only take the selection — it lit a border and did nothing else, so
    /// reaching the row a card stands for cost a click on *Open project* and
    /// then a second one on the row, with the card's own click a no-op in
    /// between. The jump chip is untouched by this: it is a `Button` inside
    /// the card, so AppKit gives it the click and the card's tap never fires,
    /// and *Open project* still drills without opening anything.
    private func openCard(_ agent: Agent, target: DrillTarget) {
        actions.disarm()
        Trace.log("card open \(agent.nickname)")
        drill(target, selecting: agent.id)
        Motion.animate(.snappy(duration: 0.18), reduced: reduceMotion) {
            expanded = agent.id
            // Same fresh-ascent reset as `open`: the row must not arrive in
            // the drill-in believing it is on its way down.
            folding.remove(agent.id)
            fullText.remove(agent.id)
        }
        // The drill-in is a different subtree and brings its own proxy, so the
        // scroll is booked for after the swap rather than taken against the
        // grid that is on its way out.
        Task { @MainActor in
            try? await Task.sleep(for: .milliseconds(220))
            guard expanded == agent.id else { return }
            Motion.animate(.snappy(duration: 0.18), reduced: reduceMotion) {
                scroller?.scrollTo(agent.id, anchor: .bottom)
            }
        }
    }

    private func popDrill() {
        guard drilled != nil else { return }
        Trace.log("drill pop")
        Motion.animate(.snappy(duration: 0.18), reduced: reduceMotion) {
            drilled = nil
        }
        syncKeyFlags()
    }

    private var filterField: some View {
        HStack(spacing: 6) {
            Image(systemName: "line.3.horizontal.decrease")
                .font(.system(size: 10))
                .foregroundStyle(Theme.subtle)
            TextField("Filter by name, project, branch…", text: filterBinding)
                .textFieldStyle(.plain)
                .font(.system(size: 11.5))
                .focused($filterFocused)
                // Return belongs to the selected row, not to the field: the
                // whole point of typing here is to reach a row and act on it.
                .onSubmit { if let agent = selectedAgent { actions.jump(agent, client: client) } }
            if !filter.isEmpty {
                Button {
                    filter = ""
                    filterFocused = false
                } label: {
                    Image(systemName: "xmark.circle.fill")
                        .font(.system(size: 10))
                        .foregroundStyle(Theme.subtle)
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel("Clear the filter")
            }
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 4)
        .background(Color.primary.opacity(0.06), in: RoundedRectangle(cornerRadius: 6))
        .padding(.horizontal, 14)
        .padding(.bottom, 8)
    }

    private var noMatches: some View {
        VStack(spacing: 4) {
            Text("No agent matches “\(filter)”")
                .font(.callout).foregroundStyle(Theme.muted)
            Text("\(totalRows) hidden")
                .font(.caption).foregroundStyle(Theme.subtle)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 26)
    }


    private func logDictationGate() {
        let s = client.context.settings
        DictationFocus.logGate(
            whisper: s.macwhisperInstalled,
            trusted: s.accessibilityTrusted,
            label: s.dictationShortcutLabel)
    }

    /// First attention row **the current surface actually draws**, when none
    /// of those is already selected. On open this aims the highlight at what
    /// needs a human; it must never select a row `visibleItems` does not hold,
    /// because the `visibleRows` onChange nils exactly such a selection and
    /// the two would ping-pong. Raw `attentionRows` spans every tab and is
    /// deliberately not consulted here.
    private func selectTopAttentionIfNeeded() {
        // The right side lists no agents and no Needs you entries, so there is no row for the
        // highlight to land on, and a selection opens a detail over the
        // board: nothing selects itself. A press, a banner tap or a focus
        // request still selects through `show(_:)`.
        if !aimsAtAttention { return }
        // A card was just revealed on the board, and the board is what the
        // reader asked for: the top waiter's detail must not cover it. Read,
        // not consumed — the same hold has to survive to the snapshot aim
        // (`RailLayout.aimAfterSnapshot`), which is where it is spent.
        if revealedForCard { return }
        let drawn = visibleItems.filter { inAttention($0.row) }
        guard !drawn.isEmpty else { return }
        if let selected, drawn.contains(where: { $0.id == selected }) {
            return
        }
        // A row we were *asked* to show keeps the selection even when it does
        // not need anyone. Without this, opening a hidden panel on a running
        // agent handed the highlight straight back to the top waiter — the
        // answer to "take me to this one" would be a different one.
        if let selected, selected == focusedRow { return }
        selected = drawn.first?.id
    }

    // MARK: - Focus

    /// Apply an outstanding focus request, if there is one and the row exists.
    ///
    /// Idempotent by sequence number, so the three deliverers — the request
    /// landing, the panel becoming visible, the next snapshot — can all call it.
    /// A request naming a session the snapshot does not carry is *kept*: the tap
    /// on a banner routinely beats the snapshot that would have listed the row.
    private func syncFocus() {
        openNeedAsked()
        guard let request = focus.request, request.seq != appliedFocus else { return }
        guard client.visible else { return }
        guard let row = focusableRow(request.sessionId) else { return }
        appliedFocus = request.seq
        pressMissionRow(row)
        // After the move, which stamps an Inbox press: this one is a banner's.
        PanelUsage.shared.stamp(.banner)
    }

    /// The entry the strip's menu or the Dock's asked for, on the first live
    /// picture: an entry that has gone meanwhile is the list.
    @State private var needAsked: String?
    private func openNeedAsked() {
        guard let id = needAsked, client.visible, client.live else { return }
        needAsked = nil
        guard let item = needs.items.first(where: { $0.id == id }) else {
            if selected != nil { deselect() }
            return nav.go(.dashboard, via: .menu)
        }
        PanelUsage.shared.stamp(.menu)
        open(item: item)
    }

    /// Every row a request could name — live, finished or abandoned, and the
    /// Lead Agents rows the fleet's lists leave out. Open what it answers with
    /// `pressMissionRow`, which sends those to their own tab.
    private func focusableRow(_ sessionId: String) -> SectionRow? {
        if let row = (liveRows + finishedRows + abandonedRows)
            .first(where: { $0.agent.sessionId == sessionId }) { return row }
        guard !sessionId.isEmpty,
              let (agent, bucket) = client.snapshot.agents.row(session: sessionId),
              let category = Category(rawValue: bucket) else { return nil }
        return SectionRow(agent: agent, category: category)
    }

    /// Put one row in front of the reader, opened, wherever it happens to live.
    ///
    /// One destination: the process table. Every row — waiter, tombstone or
    /// stuck job — lives on its own project's tab now, so the old band branch
    /// is gone with the hoist (it aimed `bandScroller`, a proxy the undrawn
    /// band never set, so focusing a waiter scrolled nothing). The row's
    /// project tab is selected — a finished or abandoned row's footer is
    /// unrolled in the same breath, because a selection aimed into a
    /// rolled-up footer is a highlight on a row that is not drawn — the row
    /// is selected and expanded, its message is unfolded (the difference
    /// between landing on the row and landing on what it said) and the table
    /// scrolls to it.
    @State private var collaborationHelper = ""
    /// A Jump to a terminal Dark Army hosts: the row it named and a count
    /// that steps on every press. The pane opens on its Terminal tab while
    /// this names the selected row; any other selection drops it, so a plain
    /// click still lands on Details (`DetailTab.defaultTab`).
    @State private var terminalRequest: TerminalRequest?
    private func showCollaboration(provider: String, session sid: String, helper: String) {
                                let fleet = client.snapshot.agents
                                let groups: [(Category, [Agent])] = [(.running, fleet.running),
                                    (.waiting, fleet.waiting), (.sleeping, fleet.sleeping),
                                    (.finished, fleet.finished), (.abandoned, fleet.abandoned)]
                                let targets = groups.flatMap { category, agents in
                                    agents.filter { $0.sessionId == sid && $0.provider == provider }
                                        .map { SectionRow(agent: $0, category: category) }
                                }
                                if targets.count == 1 {
                                    pressMissionRow(targets[0])
                                    collaborationHelper = isMission(targets[0]) ? "" : helper
                                }
    }


    private func show(_ row: SectionRow, chat: Bool = false) {
        collaborationHelper = ""
        let agent = row.agent
        Trace.log("focus \(agent.nickname)")
        actions.disarm()
        // A request for a row outranks a card hold.
        revealedForCard = false
        // A filter is a view of the fleet, and the row asked for may not be in
        // it. Clearing it is the same call the disclosure makes when it folds.
        if !filter.isEmpty {
            filter = ""
            filterFocused = false
        }
        focusedRow = agent.id
        foldProjects(true)
        selectedTab = .project(agent.project)
        // An older Jump to this agent would turn its page back to the terminal.
        if chat { terminalRequest = nil }
        pick(agent.id, chat: chat)
        Motion.animate(.snappy(duration: 0.18), reduced: reduceMotion) {
            if row.category == .finished || row.category == .abandoned {
                collapsed.remove(.category(row.category))
            } else {
                collapsed.remove(.active)
            }
            expanded = agent.id
            // The ladder's fresh-ascent reset is right for a click and wrong
            // here, where the whole point is to arrive already reading.
            folding.remove(agent.id)
            _ = fullText.insert(agent.id)
        }
        // The tab swap rebuilds the table subtree and brings its own proxy,
        // so the scroll is booked for after the swap — the delayed shape
        // `openCard` uses — rather than taken against the list on its way out.
        Task { @MainActor in
            try? await Task.sleep(for: .milliseconds(220))
            guard selected == agent.id else { return }
            Motion.animate(.snappy(duration: 0.18), reduced: reduceMotion) {
                scroller?.scrollTo(agent.id, anchor: .center)
            }
        }
        syncKeyFlags()
    }


    private func setStripEditing(_ focused: Bool) {
        stripEditing = focused
        keys.editing = focused || filterFocused || board.searchFocused
        if nav.commandState.messageField != MessageFieldFocus.shared.active {
            publishCommandState()
        }
    }

    /// Which rung a click on a row's body climbs.
    ///
    /// Up: open the row, then unfold its message. Down, one rung per click in
    /// the order they were opened: fold the message, then close the row. The
    /// middle rung — open, message folded — reads the same going up and coming
    /// down, so the direction comes from `folding`, which is what the previous
    /// click left behind.
    ///
    /// **It lives here rather than in the row** because every term in it is
    /// `PanelView` state, and a row is a value type SwiftUI may hand a click to
    /// while holding a copy built several snapshots ago. Read from the row, the
    /// ladder decided from that copy; read from here, it decides from the state
    /// the panel is actually in. That is the difference between a second click
    /// unfolding the text and a second click shutting the row it never saw open.
    private func tap(_ agent: Agent,
                     showsMessage: Bool,
                     hasHiddenText: Bool,
                     scroll: ScrollViewProxy) {
        let isOpen = expanded == agent.id
        let isFull = fullText.contains(agent.id)
        Trace.log("ladder \(agent.nickname) open=\(isOpen) msg=\(showsMessage)"
                  + " full=\(isFull) cut=\(hasHiddenText)"
                  + " folding=\(folding.contains(agent.id))")
        if isOpen, showsMessage, isFull {
            toggleFullText(agent)
        } else if isOpen, showsMessage, hasHiddenText, !folding.contains(agent.id) {
            toggleFullText(agent)
        } else {
            open(agent, scroll: scroll)
        }
    }

    /// Expand a row — and bring what it just grew into view.
    ///
    /// The detail is roughly a row and a half tall and opens *below* the row, so
    /// on a short panel it used to unfold past the bottom edge: the row you
    /// clicked stayed put, nothing visibly happened, and the panel read as
    /// "the bottom rows are not clickable". Anchored `.bottom` because it is
    /// the newly revealed foot that has to land on screen, not the row; the
    /// scroll is a no-op when the detail already fits. Growing the window to
    /// the new ideal height is what actually makes room; this only scrolls
    /// if the list is already at its cap.
    ///
    /// Twice, deliberately. The first call runs against the layout *before* the
    /// detail exists, so it can only scroll to where the row is now; the second
    /// runs after the expansion animation has given the row its full height.
    private func open(_ agent: Agent, scroll: ScrollViewProxy?) {
        let opening = expanded != agent.id
        Trace.log("open \(agent.nickname) → \(opening ? "expanded" : "closed")")
        // A click is also an aim: the keyboard and the mouse have to agree about
        // which row is current, or ↓ after a click would resume from wherever
        // the keyboard was last, which is somewhere the user is not looking.
        selected = agent.id
        Motion.animate(.snappy(duration: 0.18), reduced: reduceMotion) {
            expanded = opening ? agent.id : nil
            // An open is the foot of a fresh ascent, so it clears any memo of
            // the last descent — otherwise a row closed and reopened would
            // arrive already believing it was on its way down.
            folding.remove(agent.id)
            if opening { scroll?.scrollTo(agent.id, anchor: .bottom) }
            // Folding the row folds everything it grew. The row is a ladder now
            // — detail, then message, then closed — and a close that left the
            // message unfolded would make the next click on the same row skip a
            // rung and land somewhere the last click did not leave it.
            else { fullText.remove(agent.id) }
        }
        guard opening else { return }
        Task {
            try? await Task.sleep(for: .milliseconds(200))
            guard expanded == agent.id else { return }
            Motion.animate(.snappy(duration: 0.18), reduced: reduceMotion) {
                scroll?.scrollTo(agent.id, anchor: .bottom)
            }
        }
    }

    /// Unfold or refold one row's last words. Independent of `expanded`: the
    /// detail and the message are two different questions about the same row.
    ///
    /// It also records which way the row is now travelling, whichever control
    /// called it — the chevron and the row-sized target have to leave the ladder
    /// in the same state, or hitting the chevron to fold the message would arm
    /// the *up* rung for the click that follows.
    private func toggleFullText(_ agent: Agent) {
        Motion.animate(.snappy(duration: 0.18), reduced: reduceMotion) {
            if fullText.contains(agent.id) {
                fullText.remove(agent.id)
                folding.insert(agent.id)
            } else {
                fullText.insert(agent.id)
                folding.remove(agent.id)
            }
        }
    }

    /// Roll a section up or down. Collapsing the section an expanded row lives in
    /// closes that row too — otherwise its detail would be the only thing left of
    /// a section that is supposed to be hidden, and reopening the section would
    /// find it still unfolded.
    private func toggle(_ section: PanelSection, rows: [SectionRow]) {
        // Belt to the header's braces: a non-collapsible header draws no
        // chevron and sends no toggle, but a second entry point (a future
        // keyboard binding, say) must not be able to fold it either.
        guard section.isCollapsible else { return }
        Motion.animate(.snappy(duration: 0.18), reduced: reduceMotion) {
            if collapsed.contains(section) {
                collapsed.remove(section)
            } else {
                collapsed.insert(section)
                if let open = expanded, rows.contains(where: { $0.id == open }) {
                    expanded = nil
                }
                if let sel = selected, rows.contains(where: { $0.id == sel }) {
                    selected = nil
                }
            }
        }
    }

    private var allEmpty: Bool {
        Category.allCases.allSatisfy { rows($0).isEmpty }
    }

    /// A card belongs to the row of the session that raised it — the message is
    /// the reason that session is in the section it is in, so repeating it in a
    /// separate list would say the same thing twice.
    private func card(for agent: Agent) -> Notification? {
        snapshot.notifications.first { $0.sessionId == agent.sessionId }
    }


    /// The tool call this agent is blocked on, if Dark Army's channel relayed one.
    /// At most one is drawn: a session can only be stopped at one prompt at a
    /// time, and stacking two on a row would say otherwise.
    /// Lead Agents' chat answers a dialog in place: the same bars the
    /// agent detail draws, only while something is waiting to be pressed.
    private func missionAnswers(_ session: String) -> CommAnswers? {
        guard let (agent, bucket) = snapshot.agents.row(session: session),
              let category = Category(rawValue: bucket) else { return nil }
        let waiting = prompt(for: agent)
        // A prompt answered here stays "ours" until the daemon drops it:
        // returning nil in that gap swapped the chat to its plain ask card
        // and back, a flicker on every Allow.
        let held = snapshot.permissions.contains { $0.sessionId == session }
        guard waiting != nil || held || !agent.questionList.isEmpty
                || !actions.refusal(for: agent).isEmpty else { return nil }
        // The chat builds the bars itself (`MissionChatPane.answerBars`)
        // from these plain values, so an unchanged ask compares equal.
        return CommAnswers(agent: agent, category: category,
                           card: card(for: agent), prompt: waiting, actions: actions)
    }

    private func prompt(for agent: Agent) -> PermissionPrompt? {
        guard !agent.sessionId.isEmpty else { return nil }
        return snapshot.permissions.first {
            $0.sessionId == agent.sessionId && !actions.answered.contains($0.requestId)
        }
    }

    /// Whether a row belongs in the pinned attention section: blocked in the
    /// `waiting` bucket, holding a notification card, or stopped on a
    /// permission prompt. The three reads that define it are the same ones the
    /// row itself renders from, so the section and the row's own furniture
    /// cannot disagree — and because `prompt(for:)` already excludes answered
    /// prompts, clicking Allow drops the row back to its project on the very
    /// next recompute, before the daemon has even confirmed.
    private func needsHuman(_ row: SectionRow) -> Bool {
        row.category == .waiting
            || card(for: row.agent) != nil
            || prompt(for: row.agent) != nil
    }

    /// Where the row is *drawn*, which is `needsHuman` plus a short dwell.
    ///
    /// `needsHuman` is a pure function of the snapshot and it flaps, because the
    /// two things it reads flap: every `Stop`/`Notification` hook raises the
    /// stock wait card and the next tool event dismisses it again, so a session
    /// that ends a turn and resumes — an orchestrator with live subagents, a row
    /// at idle 0s — crosses between `waiting` and `running` at turn cadence. The
    /// attention section and the project sections are two different `ForEach`
    /// subtrees, so each crossing *destroys the row's view here and builds a new
    /// one there*, and a click whose mouse-down and mouse-up straddle a push is
    /// silently cancelled: measured, three full pushes inside 34ms, and rows
    /// that could not be opened at all until the flap stopped.
    ///
    /// So the row leaves late and arrives on time. The dwell is only ever a
    /// delay on *leaving*: nothing that needs a human is held back for a
    /// moment, which is the one property this section exists to guarantee. What
    /// it costs is a row that says "needs you" for a few seconds after it went
    /// back to work — and that was already the picture, since a flapping row
    /// spent half its time drawn there anyway.
    private func inAttention(_ row: SectionRow) -> Bool {
        needsHuman(row) || attentionHold.contains(row.agent.id)
    }

    /// Order inside the attention section. See the call site for the argument.
    private func attentionRank(_ row: SectionRow) -> Int {
        if prompt(for: row.agent) != nil { return 0 }
        if card(for: row.agent) != nil { return 1 }
        if row.category == .waiting { return 2 }
        // Held by the dwell alone: it asked for nothing on this snapshot, so it
        // sorts under everything that did, and is the first to go.
        return 3
    }

    /// Re-stamp the dwell from the snapshot that has just arrived.
    ///
    /// Driven by the push rather than by a timer: a repeating timer would
    /// re-render the whole list every second, which is the cost this fix exists
    /// to reduce. The one-shot below is the backstop for the case where the
    /// pushes stop while a row is still held — otherwise it would sit in the
    /// attention section until the daemon next said anything at all.
    private func refreshAttentionHold() {
        let now = Date()
        let rows = liveRows
        let liveIds = Set(rows.map(\.agent.id))
        var seen = stamps.seen.filter { liveIds.contains($0.key) }
        for row in rows where needsHuman(row) {
            seen[row.agent.id] = now
        }
        for id in actions.skipDwell {
            seen.removeValue(forKey: id)
        }
        for (id, at) in seen where now.timeIntervalSince(at) >= Self.attentionDwell {
            seen.removeValue(forKey: id)
        }
        stamps.seen = seen
        let next = Set(seen.keys)
        if next != attentionHold {
            Motion.animate(.snappy(duration: 0.18), reduced: reduceMotion) { attentionHold = next }
        }
        // Outside the equality check, and that is the whole point of the
        // backstop. Armed only on ticks where the held set *changed*, it was
        // never armed on the one case it exists for: a row arrives in the hold,
        // the next snapshot re-stamps it without changing the set, and then the
        // pushes stop (daemon restart, panel hidden, stream dropped). With
        // nothing scheduled and nothing arriving, the row sat in "Needs you"
        // indefinitely — the failure this section is supposed to prevent.
        scheduleAttentionSweep()
    }

    /// One pending sweep at a time, fired just past the dwell. Cheap, and it
    /// only ever runs while something is actually being held.
    private func scheduleAttentionSweep() {
        guard !attentionHold.isEmpty, !sweepScheduled else { return }
        sweepScheduled = true
        DispatchQueue.main.asyncAfter(deadline: .now() + Self.attentionDwell + 0.1) {
            sweepScheduled = false
            refreshAttentionHold()
        }
    }

    // MARK: - First-run checklist

    /// Feed the current snapshot to the opening's state machine and persist
    /// completion the moment it is decided. Every caller is on the main
    /// actor; the write is one merge into `panel-position.json`.
    private func advanceChecklist() {
        if onboarding.advance(snapshot: snapshot, completed: checklistCompleted),
           !checklistCompleted {
            checklistCompleted = true
            PanelPlacement.saveChecklistCompleted(true)
        }
        if onboarding.decided {
            FirstVisitGate.shared.settle(
                listShown: onboarding.placement == .checklist,
                completed: checklistCompleted)
        }
    }

    /// B5: no folder of the person's own is enrolled yet, so the checklist
    /// is the wide pane's (`FirstRunChecklist.centred`).
    private var checklistCentred: Bool {
        FirstRunChecklist.centred(placement: onboarding.placement,
                                  enrollment: snapshot.enrollment)
    }

    /// The checklist, drawn in the rail or centred in the wide pane.
    private func checklistView(centred: Bool) -> some View {
        let settings = client.context.settings
        return FirstRunChecklistView(
            progress: FirstRunChecklist.progress(
                root: onboarding.selectedRoot, enrollment: snapshot.enrollment),
            completed: onboarding.placement == .completed,
            folders: FirstRunChecklist.candidates(enrollment: snapshot.enrollment),
            selectedRoot: onboarding.selectedRoot,
            launchLine: FirstRunChecklist.launchLine(settings.launch),
            notificationsDenied: FirstRunChecklist.notificationsDenied(
                settings.notificationStatus),
            enrolling: checklistEnrolling,
            enrolError: checklistEnrolError,
            onChooseRoot: { root in
                onboarding.choose(root: root)
                advanceChecklist()
            },
            onEnrol: enrolFromChecklist,
            onNotificationSettings: {
                Panel.send(action: "open_notification_settings")
            },
            onFirstCard: openFirstCard,
            onNewTerminal: offersAdhocTerminal ? { openSetupTerminal() } : nil,
            enrolNote: checklistEnrolNote,
            hooks: settings.launch.hooks.status,
            hasCard: snapshot.board.cards.contains { $0.root == onboarding.selectedRoot },
            paired: !snapshot.devices.devices.isEmpty,
            centred: centred)
    }

    /// The Start step's **New terminal…**: the sheet with the followed folder
    /// already chosen.
    private func openSetupTerminal() {
        guard offersAdhocTerminal else { return }
        adhocRoot = onboarding.selectedRoot ?? ""
        adhocRefusal = ""
        adhocSheetShown = true
        PanelAnalytics.track("first_hour_pressed", ["what": "setup_terminal"])
    }

    /// **Show setup again**: the list is drawn whatever was recorded.
    private func showSetupAgain() {
        PanelAnalytics.track("first_hour_pressed", ["what": "setup_again"])
        checklistCompleted = false
        PanelPlacement.saveChecklistCompleted(false)
        onboarding = FirstRunChecklist.Opening()
        onboarding.decided = true
        onboarding.placement = .checklist
        nav.go(.dashboard)
        advanceChecklist()
    }

    /// The strip over the page: a quiet launch anywhere, what the Mac lacks
    /// on the Dashboard and the welcome.
    private var firstHourStrip: some View {
        FirstHourStrip(
            rows: dashboardOpen || checklistCentred
                ? SetupRow.problems(client.context.settings.setupRows) : [],
            quiet: snapshot.enrollment.quiet,
            onOpen: { launch in
                PanelAnalytics.track("first_hour_pressed", ["what": "quiet_terminal"])
                quietShown = launch
            })
    }

    /// "Setup complete"'s `firstCardAction`: the board's own new-card path
    /// (`BoardState.openComposer`, what `+ NEW CARD` calls). Filed under the
    /// folder the checklist followed — not the busiest live project, which
    /// on a developer's Mac is Dark Army's own checkout — but only where the
    /// board offers that folder (`FirstRunChecklist.firstCardFiling`);
    /// otherwise blank. The composer is its own window, so it opens from any
    /// tab; the detail is closed so the board stands behind it. Nothing is
    /// sent to the daemon by the press itself.
    private func openFirstCard() {
        deselect()
        let filing = FirstRunChecklist.firstCardFiling(
            selectedRoot: onboarding.selectedRoot,
            boardProjects: snapshot.board.projects)
        board.openComposer(defaultProject: filing.project, defaultRoot: filing.root,
                           offeredTools: snapshot.board.tools)
    }

    /// Step 1's button: the same chooser the settings window uses, with the
    /// answer shown here. A cancel is inert; a refusal is drawn in the
    /// daemon's words; a success ticks nothing itself — the next snapshot
    /// lists the folder, and that is the tick.
    private func enrolFromChecklist() {
        guard !checklistEnrolling else { return }
        checklistEnrolError = ""
        checklistEnrolNote = ""
        checklistEnrolling = true
        SettingsActions.enrolChosenFolder(client: client) { result in
            checklistEnrolling = false
            guard let result else { return }
            checklistEnrolError = result.ok ? "" : result.detail
            if result.ok {
                checklistEnrolNote = SettingsActions.enrolNote(result.detail)
                Task { await client.refresh() }
            }
        }
    }

    // MARK: - Regions


    private var projectTabStrip: some View {
        ProjectTabStrip(
            tabs: projectTabs,
            selected: resolvedTab,
            counts: tabCounts,
            flagged: tabFlags,
            enabled: filter.isEmpty,
            onSelect: selectTab)
    }

    /// The Chief column — the right side on every top view
    /// (`ChiefColumn.swift`). BrandBar and the board sit outside it.
    private func chiefColumn() -> some View {
        ChiefColumn(
            client: client,
            missionShown: missionOnScreen,
            hasOwnQuestion: chiefOwnQuestionShown,
            onOpenChief: { openChiefFromBanner(surface: "column", side: .chat) },
            onTerminal: ProjectRailRules.chiefTab(in: client.snapshot.mission) == nil
                ? nil : { showChiefTerminal() },
            onHide: { perform(.column) },
            asks: { chiefQueueList },
            chat: { chiefColumnChat },
            agents: { width, middle in
                AgentsColumn(
                    client: client, board: board, needs: needs,
                    sessionCards: sessionCards,
                    refusals: actions.refusals,
                    width: width, overlay: bands.overlayColumn, middle: middle,
                    onOpen: { pressAgentTile($0) },
                    onShowCard: { sid in showCard(session: sid) },
                    onJump: { sid in
                        if let row = focusableRow(sid) {
                            jumpFromList(row)
                        } else {
                            Trace.log("list jump — gone \(sid.prefix(8))")
                        }
                    },
                    onPutAway: { actions.putAwayRefusal($0) },
                    onNewTerminal: offersAdhocTerminal ? { perform(.newTerminal) } : nil)
            },
            onShowNow: { await showChiefHeld($0) },
            place: nav.spot.place)
    }

    /// **Show it to me now** on a question he still has.
    private func showChiefHeld(_ id: String) async -> String {
        let result = await client.chiefQueueSnooze(id: id, choice: "wake")
        return result.ok ? "" : result.detail
    }

    /// A press on an agent: a Lead or Support tab, a session or a gone card.
    private func pressAgentTile(_ tile: AgentTile) {
        switch AgentPress.target(tile) {
        case .missionTab(let id):
            pressSupport(id)
        case .session(let sid):
            if let row = focusableRow(sid) {
                openAgentRow(row)
            } else {
                Trace.log("list press — gone \(sid.prefix(8))")
            }
        case .card(let id):
            if let card = client.snapshot.board.cards.first(where: { $0.id == id }) {
                board.openEditor(card, client: client)
            } else {
                Trace.log("list press — card gone \(id.prefix(8))")
            }
        }
    }

    /// Open one agent in the middle. The Terminals view is routed here and
    /// not left to `onChange(of: selected)`: a second press on the same tile
    /// changes nothing there.
    private func openAgentRow(_ row: SectionRow) {
        if isMission(row) {
            pressMissionRow(row)
            return
        }
        show(row)
        routeTerminals(to: row.agent.id)
    }

    /// A tile's `↗`: the process table's own jump. A Lead or Support tab
    /// belongs to no project, so the board's filter stays where it is.
    private func jumpFromList(_ row: SectionRow) {
        if !isMissionSession(row.agent.sessionId) { followProject(of: row.agent) }
        actions.jump(row.agent, client: client)
    }

    private func isMissionSession(_ sessionId: String) -> Bool {
        FleetMapPress.tab(of: sessionId, mission: client.snapshot.mission) != nil
    }

    /// He asks the person something of his own.
    private var chiefOwnQuestionShown: Bool {
        ChiefOwnQuestionRules.row(in: snapshot) != nil
    }

    /// His raw terminal in the middle, whatever the chat | terminal setting
    /// says.
    private func showChiefTerminal() {
        guard let tab = ProjectRailRules.chiefTab(in: client.snapshot.mission) else { return }
        MissionTabChoice.shared.chiefSide = .chat
        MissionTabChoice.shared.flipped = ChiefPlacement.flippedForTerminal(
            preference: client.context.settings.commChat)
        pressSupport(tab.id)
    }

    /// The Chief Agent's chat, mounted in the column and nowhere else: his
    /// conversation with its question dock and the composer with hold-to-talk.
    /// None alive: his off-duty page, with the field that wakes him.
    @ViewBuilder
    private var chiefColumnChat: some View {
        let mission = snapshot.mission
        if let tab = ProjectRailRules.chiefTab(in: mission), !tab.sessionId.isEmpty {
            let status = CommRules.status(
                available: mission.available, alive: tab.alive,
                exited: false, sessionId: tab.sessionId,
                rowState: snapshot.agents.row(session: tab.sessionId)?.1 ?? "")
            MissionChatPane(session: tab.sessionId, client: client,
                            status: status,
                            onInputFocus: { setStripEditing($0) },
                            onShowTerminal: { showChiefTerminal() },
                            name: ChiefAgent.title,
                            chief: true,
                            answers: missionAnswers(tab.sessionId),
                            onAskHold: { keys.askHeld = $0 },
                            showsAskDock: !chiefOwnQuestionShown)
                .equatable()
                .id(tab.sessionId)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .modifier(MissionFocusHeartbeat(session: tab.sessionId, client: client))
        } else {
            let up = ProjectRailRules.chiefTab(in: mission)?.alive == true
            ClosedChatPage(page: snapshot.generatedAt == 0 ? .connecting
                               : up ? .starting(name: ChatOpener.Target.chief.name, target: .chief)
                               : .chief,
                           client: client, refused: nav.agentNotes[.chief] ?? "", column: true,
                           onInputFocus: { setStripEditing($0) },
                           open: { self.openChiefFromBanner(surface: "column", side: .chat) })
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    /// The New terminal window's content.
    @ViewBuilder
    private var adhocSheet: some View {
        AdhocTerminalSheet(
            projects: snapshot.enrollment.enrolled,
            tools: snapshot.board.tools,
            installed: snapshot.board.installed,
            root: $adhocRoot, tool: $adhocTool,
            localChoices: AdhocSpawn.localChoices(
                tool: adhocTool,
                models: snapshot.board.localModels + snapshot.board.routerModels,
                terminalSupported: snapshot.localModel.terminalSupported),
            localNote: snapshot.board.localNote,
            routerNote: snapshot.board.routerNote,
            localModel: $adhocLocalModel,
            refusal: adhocRefusal, working: adhocWorking,
            start: spawnAdhocTerminal)
    }

    /// Whether the top bar's "+" is drawn. One read of `AdhocSpawn.shouldOffer`, so
    /// the view decides nothing the enum does not.
    private var offersAdhocTerminal: Bool {
        AdhocSpawn.shouldOffer(
            dispatchEnabled: snapshot.board.dispatchEnabled,
            enrollmentAvailable: snapshot.enrollment.available,
            enrolled: snapshot.enrollment.enrolled,
            tools: snapshot.board.tools)
    }

    /// Ask the daemon for a terminal with no card behind it. The sheet stays
    /// up on a refusal, holding the daemon's own sentence; a success closes
    /// it and the session arrives in the fleet like any other.
    private func spawnAdhocTerminal() {
        guard AdhocSpawn.canStart(root: adhocRoot, tool: adhocTool),
              !adhocWorking else { return }
        adhocWorking = true
        adhocRefusal = ""
        adhocArrival = AdhocArrival(
            project: AdhocArrival.project(root: adhocRoot,
                                          roots: snapshot.board.openProjectRoots,
                                          enrolled: snapshot.enrollment.enrolled),
            known: Set(terminalEntries.map(\.sessionId)))
        Task { @MainActor in
            // Only a local choice, only on Claude, and only one the daemon
            // still lists: anything else opens on Claude's servers.
            let model = AdhocSpawn.model(
                tool: adhocTool, picked: adhocLocalModel,
                models: snapshot.board.localModels + snapshot.board.routerModels)
            if !model.isEmpty {
                PanelAnalytics.track("local_model_chosen",
                                     ["surface": "terminal",
                                      "backend": model.hasPrefix("router:")
                                          ? "router" : "ollama"])
            }
            let result = await client.spawnTerminal(root: adhocRoot,
                                                    tool: adhocTool,
                                                    model: model)
            adhocWorking = false
            if result.ok {
                adhocSheetShown = false
                await client.refresh()
            } else {
                adhocArrival = nil
                adhocRefusal = result.detail
            }
        }
    }

    private var navigationRequests: AnyPublisher<Foundation.Notification, Never> {
        NotificationCenter.default.publisher(for: .panelShowSession)
            .merge(with: NotificationCenter.default.publisher(for: .panelShowCard))
            .merge(with: NotificationCenter.default.publisher(for: .panelOpenComm))
            .eraseToAnyPublisher()
    }

    /// The standing conversations show their chat, whatever they were left on.
    private func showChatView() {
        MissionTabChoice.shared.flipped = ChiefPlacement.flippedForChat(
            preference: client.context.settings.commChat)
    }

    private func receiveNavigation(_ note: Foundation.Notification) {
        let wanted = CardSessionDoors.tab(note.userInfo)
        if wanted != nil || note.userInfo?["terminal"] as? Bool == true { terminalsShowGit = false }
        if note.name == .panelOpenComm {
            if wanted == .chat { showChatView() }
            // The talk bubble of a hold that went to the Chief Agent.
            if note.object as? String == "chief" {
                openChiefFromBanner(surface: "talk", side: .chat)
                return
            }
            // The tab an unsent message names, else the main Lead's: the
            // talk bubble's words went to him (`TalkMissionReading`).
            let tab = note.userInfo?["tab"] as? String ?? ""
            if ProjectRailRules.isChief(tab, mission: client.snapshot.mission) {
                MissionTabChoice.shared.chiefSide = .chat
            }
            openMissionTab(tab)
            return
        }
        if note.name == .panelShowCard {
            guard let card = note.object as? BoardCard else { return }
            showCard(card: card)
        } else {
            guard let sid = note.object as? String else { return }
            if let provider = note.userInfo?["provider"] as? String {
                showCollaboration(provider: provider, session: sid,
                                  helper: note.userInfo?["helper"] as? String ?? "")
            } else if let tab = FleetMapPress.tab(of: sid, mission: client.snapshot.mission) {
                // A standing agent opens in its own tab, a jump in the
                // terminal view. Before the row branch: a Lead has an
                // agent row too, and would open its detail page.
                if note.userInfo?["terminal"] as? Bool == true {
                    MissionTabChoice.shared.flipped = ChiefPlacement.flippedForTerminal(
                        preference: client.context.settings.commChat)
                } else if wanted == .chat {
                    showChatView()
                }
                if ProjectRailRules.isChief(tab, mission: client.snapshot.mission) {
                    let named = wanted == .chat || note.userInfo?["terminal"] as? Bool == true
                    MissionTabChoice.shared.chiefSide = named ? .chat : chiefLanding
                }
                openMissionTab(tab)
            } else if let row = focusableRow(sid) {
                if let wanted { detailMemory.setTab(wanted, for: sid) }
                show(row, chat: wanted == .chat)
                if note.userInfo?["terminal"] as? Bool == true, row.agent.ownTerminal {
                    terminalRequest = TerminalRequest(
                        agentId: row.agent.id, seq: (terminalRequest?.seq ?? 0) + 1)
                    // Steer the open Terminals view now: `selected` may not
                    // have changed, so its `onChange` may never fire.
                    routeTerminals(to: row.agent.id)
                }
            } else {
                // Named by nothing on the snapshot: stay, never land elsewhere.
                Trace.log("show session — gone \(sid.prefix(8))")
            }
        }
    }

    /// Bring the board up with this card as the visible result.
    ///
    /// Re-resolved by id against the current snapshot rather than captured at
    /// draw time: a card can be deleted or finish between the frame that drew
    /// the control and the press. A miss is a logged no-op, never a stale
    /// reveal. The drop-is-dispatch re-check, applied to a reveal.
    ///
    /// The phrase is an ordinary search, not a hidden filter mode — the field
    /// stays editable and its × clears it — so the board's search focus flag is
    /// deliberately untouched: the press aims the board, it does not take the
    /// keyboard. It is `CardToken`'s id phrase rather than the card's title:
    /// a title matches siblings that share words and an untitled card matches
    /// nothing at all, where the id names this card and only this card — the
    /// same phrase the editor's own jump writes.
    private func showCard(card: BoardCard) {
        let current = client.snapshot.board.cards.filter { $0.id == card.id && $0.root == card.root }
        guard current.count == 1, let live = current.first else {
            Trace.log("show card — gone \(card.id.prefix(8))")
            return
        }
        // The board does the narrowing, the scroll and the glow in one
        // place (`BoardView.reveal`): widening the project filter, writing
        // the `#card` query and scrolling the card into view. Writing the
        // query from here and leaving the scroll to nobody is what put a
        // reader on a board narrowed to one card that sat two columns to
        // the right of the pane's edge, reading as empty.
        board.requestReveal(live.id)
        nav.go(.board)
        // The card lives on the board, and the board is behind the selected
        // agent's detail while a row is selected: close it so the reveal has
        // a board to land on.
        if selected != nil {
            deselect()
            Trace.log("show card — detail closed")
        }
        // Hold the board through the open's aim: `.panelOpenBoard` on an
        // occluded panel bumps `focus.shown`, whose aim would otherwise put
        // the top waiter's detail straight over this card.
        revealedForCard = true
        // `show(nil, nil)` while the panel is already visible fronts it
        // and does not re-place — a card reveal must not yank a window
        // that is sitting on another display onto main.
        NotificationCenter.default.post(name: .panelOpenBoard, object: nil)
        Trace.log("show card \(live.id)")
    }

    /// A press on an agent's own `⌗` or `↗` is the person choosing that
    /// agent's project, so the board's project filter (the title row's
    /// `~/board/<project>`) follows it: the project shown alone, the same
    /// verb as the picker's row press. The bound card's project wins over
    /// the session's own, and a name the board does not know changes nothing.
    private func followProject(of agent: Agent) {
        let card = client.snapshot.board.card(forSession: agent.sessionId)
        let name = card?.project ?? agent.project
        guard !name.isEmpty,
              client.snapshot.board.projectNames.contains(name),
              board.projectFilter != [name] else { return }
        Trace.log("follow project \(name)")
        board.soloProjectFilter(name)
    }

    /// The `card ⌗` chip's path (the row's and the detail header's): resolve
    /// the session, then open that card in the card window — the same verb
    /// as a click on a board card (`BoardState.openEditor`). It used to run
    /// `showCard(card:)`, the board reveal, which closed the detail and
    /// narrowed the board to the one card instead of opening it. The detail
    /// stays put: the card window is its own window.
    private func showCard(session: String) {
        guard let card = client.snapshot.board.card(forSession: session) else {
            Trace.log("show card — none for \(session.prefix(8))")
            return
        }
        let current = client.snapshot.board.cards.filter { $0.id == card.id && $0.root == card.root }
        guard current.count == 1, let live = current.first else {
            Trace.log("show card — gone \(card.id.prefix(8))")
            return
        }
        board.openEditor(live, client: client)
        Trace.log("open card \(live.id)")
    }

    /// Start every startable card in one project, and keep the daemon's own
    /// report against that folder. **Nil is how the press stays absent** —
    /// launching switched off or a daemon without the verb — because a
    /// button present and inert is a promise this app cannot keep.
    private var startProjectPress: ((String) -> Void)? {
        guard client.snapshot.board.dispatchEnabled else { return nil }
        return { root in
            Task { @MainActor in
                let result = await client.boardStartProject(root: root)
                // Whether or not it succeeded: the report *is* the point of
                // the press, and it is the daemon's own words, drawn
                // verbatim.
                board.refusals[root] = result.detail
                await client.refresh()
            }
        }
    }

    /// The Agents page's groups: every session of the sidebar's projects.
    private var agentGroups: [AgentsPageRules.Group] {
        AgentsPageRules.groups(live: liveRows, finished: finishedRows,
                               abandoned: abandonedRows,
                               projects: boardMirror.projectFilter)
    }

    private var agentsPage: some View {
        let groups = agentGroups
        let named = AgentsPageRules.namesProjects(groups)
        return AgentsPage(
            groups: groups,
            collapsed: { isCollapsed($0) },
            toggle: { toggle($0.section, rows: $0.rows) },
            actions: actions, client: client,
            onNewTerminal: offersAdhocTerminal ? { perform(.newTerminal) } : nil,
            returnTo: nav.lastAgent,
            onScroller: { scroller = $0 },
            row: { processRow($0, project: named ? $0.agent.project : "") })
    }

    /// Lead Agents' own live sessions — the rows `rows(_:)` keeps out
    /// of every project list — in arrival order.
    private var missionLiveRows: [SectionRow] {
        let mission = snapshot.mission.sessionId
        let tabs = snapshot.mission.tabs.map(\.sessionId)
        return byStart(Category.live.flatMap { category in
            category.rows(snapshot.agents)
                .filter {
                    CommRules.isMissionRow(sessionId: $0.sessionId, originBy: $0.originBy,
                                           missionSessionId: mission,
                                           tabSessionIds: tabs)
                }
                .map { SectionRow(agent: $0, category: category) }
        })
    }

    /// What the dashboard's Map draws under the rail's own choice, the one the
    /// rest of the page keeps (`DashboardRules.mapRows`) — never the agents
    /// list's tab, which has no "all".
    private var mapRows: [SectionRow] {
        DashboardRules.mapRows(live: liveRows, missions: missionLiveRows,
                               selected: boardMirror.projectFilter,
                               finished: snapshot.agents.finished,
                               mission: snapshot.mission)
    }

    /// The Map, embedded in the dashboard (`FleetMapPane`, the view the Map
    /// tab drew). A portrait press leaves the dashboard the way the
    /// dashboard's own agent presses do: a project agent opens its row in the
    /// wide pane, Lead Agents' own tabs open in the Terminals view, and the
    /// way back leads to the dashboard.
    private func dashboardMap(expanded: Bool) -> some View {
        FleetMapPane(agents: mapRows,
                     activity: client.snapshot.fleetActivity,
                     board: client.snapshot.board,
                     mission: client.snapshot.mission,
                     scope: boardMirror.projectFilter,
                     visible: client.visible,
                     reduceMotion: reduceMotion,
                     selected: selected,
                     onSelect: { row in
                         trackMapPress(row, where: expanded ? "map_full" : "dashboard")
                         PanelUsage.shared.stamp(.dashboard)
                         if isMission(row) {
                             pressMissionRow(row)
                         } else {
                             show(row)
                         }
                     },
                     compact: !expanded)
            .frame(maxHeight: .infinity, alignment: .top)
    }

    /// Whether a face's press opens a Lead Agents tab. The press's own
    /// target answers, so a finished face opens its conversation too.
    private func isMission(_ row: SectionRow) -> Bool {
        FleetMapPress.target(sessionId: row.agent.sessionId,
                             originBy: row.agent.originBy,
                             mission: client.snapshot.mission) != .row
    }

    /// Count which tier of the org chart a press reached, the ring it wore
    /// and where the Map was drawn (`dashboard` or `map_full`) — enum words,
    /// nothing typed.
    private func trackMapPress(_ row: SectionRow, where place: String) {
        let role = FleetMap.role(sessionId: row.agent.sessionId, originBy: row.agent.originBy,
                                 mission: client.snapshot.mission)
        let ring = FleetMap.ringState(
            category: row.category,
            errors: client.snapshot.fleetActivity.sessions[row.agent.sessionId]?.errors ?? 0)
        let word = FleetMapPress.tabWord(FleetMapPress.target(
            sessionId: row.agent.sessionId, originBy: row.agent.originBy,
            mission: client.snapshot.mission))
        // One rare line, enum words only: where the press went.
        Trace.log("map press \(role.rawValue) → \(word)")
        PanelAnalytics.track("fleet_map_portrait_pressed",
                             ["tier": role.rawValue, "ring": ring.rawValue,
                              "where": place, "tab": word])
    }

    /// Open the session a press names: a face on the Map, a row using this
    /// Mac, a banner, a waiting entry. One of Lead Agents' is its own
    /// conversation, the main tab's included (`FleetMapPress.target`), opened by the non-toggling
    /// `openMissionTab`. Never the rail tile's `pressMission()`, which closes
    /// the view when Lead Agents already shows.
    private func pressMissionRow(_ row: SectionRow) {
        switch FleetMapPress.target(sessionId: row.agent.sessionId,
                                    originBy: row.agent.originBy,
                                    mission: client.snapshot.mission) {
        case .missionTab(let id):
            openMissionTab(id)
        case .row:
            show(row)
        }
    }

    /// What pressing a row does, shared by the table row and the map's
    /// portrait so the two can never disagree about aiming and reveals.
    private func tapRow(_ row: SectionRow) {
        actions.disarm()
        // A second click on the selected row unselects it, which
        // brings the board back (`RailLayout.selectionAfterTap`).
        selected = RailLayout.selectionAfterTap(selected: selected,
                                                tapped: row.id)
        expanded = selected
        // A click is the person choosing: no pending open aim and
        // no card hold may override it.
        aimPendingSinceShown = false
        revealedForCard = false
    }

    /// Every session's card, built once per change of the board's cards.
    private var sessionCards: [String: BoardCard] {
        sessionCardCache.map(for: client.snapshot.board)
    }

    private func processRow(_ row: SectionRow, project: String) -> some View {
        let bound = sessionCards[row.agent.sessionId]
        return ProcessRow(
            agent: row.agent,
            category: row.category,
            selected: selected == row.id,
            attention: inAttention(row),
            ticking: client.visible,
            onSelect: { tapRow(row) },
            // The row's own `⌗` and `↗`: the detail header's two chips,
            // reachable without opening the detail. Neither follows the
            // agent's project: that would take every other project's rows
            // off this list.
            onShowCard: bound == nil ? nil
                : { showCard(session: row.agent.sessionId) },
            onJump: row.agent.isJumpable
                ? { actions.jump(row.agent, client: client) } : nil,
            // The detail header's own title line, so the row names what
            // clicking it opens.
            cardLine: AgentDetailHeader.cardLine(card: bound,
                                                 sessionId: row.agent.sessionId),
            estimate: bound?.runEstimate,
            pilotLine: bound.map { client.snapshot.board.pilotLine(goal: $0) } ?? "",
            project: project)
        // The data decides a redraw, not the closures (`ProcessRow ==`).
        .equatable()
        .id(row.id)
    }

    /// A History to-do line's button, mapped onto verbs the panel already has.
    /// Nothing here merges, starts or moves a card by itself: Review & merge
    /// all arrives armed, asking for the person's confirm.
    private func historyFinding(_ finding: Insights.Finding) {
        PanelAnalytics.track("history_finding_pressed",
                             ["kind": finding.kind, "verb": finding.verb])
        switch finding.verb {
        case "review_merge_all":
            nav.go(.board)
            let state = board
            state.disarm()
            state.show(stage: .done)
            state.holdMergeAll(client: client)
        case "mission_control":
            goPlace(.leads)
        case "model_router":
            NotificationCenter.default.post(name: .panelOpenSettings,
                                            object: SettingsSectionID.models.rawValue)
        case "show_cards":
            history.findingOpen = history.findingOpen == finding.id ? "" : finding.id
        default:
            break
        }
    }

    /// The dashboard across both halves, with every press routed through
    /// the panel's own navigation so it opens nothing its own way.
    private func dashboard(inbox: [InboxItem]) -> some View {
        DashboardView(
            client: client, inbox: inbox,
            live: liveRows,
            missions: missionLiveRows,
            onOpenItem: { item in PanelUsage.shared.stamp(.dashboard); open(item: item) },
            dismiss: dismissals.controls(available: client.snapshot.inbox.available),
            onOpenAgent: { row in PanelUsage.shared.stamp(.dashboard); pressMissionRow(row) },
            onOpenTerminal: { row in
                guard row.agent.ownTerminal else {
                    actions.jump(row.agent, client: client)
                    return
                }
                PanelUsage.shared.stamp(.dashboard)
                aimTerminals(at: row.agent.sessionId)
                nav.go(.terminals)
            },
            onBoard: { PanelUsage.shared.stamp(.dashboard); nav.go(.board) },
            onInbox: { PanelUsage.shared.stamp(.dashboard); openTopWaiting() },
            onTerminals: { PanelUsage.shared.stamp(.dashboard); nav.go(.terminals) },
            onPage: { target in
                PanelUsage.shared.stamp(.dashboard)
                openPage(target)
            },
            onCardVerb: { card, verb in dashboardCardVerb(card, verb) },
            mapPane: { expanded in
                AnyView(dashboardMap(expanded: expanded))
            },
            // The rail's choice, read here where the page is built, so the
            // pinned call site in the body keeps its spelling.
            scope: boardMirror.projectFilter,
            projectNames: snapshot.board.projectNames,
            // The rail's own All and Show only, so the board and every other
            // page keep the project picked here.
            onScope: { name in
                if name.isEmpty { board.clearProjectFilter() } else { board.soloProjectFilter(name) }
            },
            mapAsked: $nav.mapAsked,
            band: askBand,
            onReviewMergeAll: {
                PanelUsage.shared.stamp(.dashboard)
                nav.go(.board)
                board.disarm()
                board.show(stage: .done)
                board.holdMergeAll(client: client)
            },
            onNextWaiting: { jumpNextWaiting() },
            onAllWaiting: { needsShown = true },
            onTestMachines: { goPlace(.testMachines, via: .dashboard) },
            onCosts: { goPlace(.costs, via: .dashboard) })
    }

    /// A card verb pressed on the dashboard: the card's window opens, with the
    /// same verb in its top row. The press, its Undo and its question are the
    /// window's own.
    private func dashboardCardVerb(_ card: BoardCard, _ verb: CardActionWeight.Verb) {
        guard let live = client.snapshot.board.cards
            .first(where: { $0.id == card.id && $0.root == card.root }) else {
            Trace.log("dashboard — card gone \(card.id.prefix(8))")
            return
        }
        board.openEditor(live, client: client)
        if verb == .answer { board.cardModel(live.id)?.focusQuestion += 1 }
        PanelUsage.shared.stamp(.dashboard)
    }

    /// One of the pages, by its tab.
    private func openPage(_ page: Tab) {
        switch page {
        case .reports: goPlace(.library, via: .dashboard)
        case .autopilot: goPlace(.autopilot, via: .dashboard)
        case .history: goPlace(.history, via: .dashboard)
        case .scouting:
            goPlace(.scout, via: .dashboard)
            // The press names Scouting, so his panel opens with it.
            let shown = columnShown
            nav.openColumn(overlay: bands.overlayColumn)
            if !shown { trackSide() }
        default: break
        }
    }

    /// Opens the next thing waiting, every kind of it: the band's button, the
    /// needs-you cell, and ⌘J past the band's last card.
    private func jumpNextWaiting() {
        guard let item = needs.next(after: lastJumped.isEmpty ? nil : lastJumped)
        else { return }
        lastJumped = item.id
        PanelUsage.shared.stamp(.inbox)
        // `self.`: the security scan reads a bare `open(` line as the access word.
        self.open(item: item)
    }

    /// The dashboard's needs-you cell and the palette's "Needs you": open the
    /// single most urgent waiting entry, read at the press. The board comes
    /// first so the detail it opens is not closed after.
    private func openTopWaiting() {
        actions.disarm()
        let top = needs.next(after: nil)
        nav.go(.board, via: .inbox)
        if let top { open(item: top) }
    }

    // MARK: - Find anything

    /// Every palette entry, built from what the panel already lists: the
    /// selected agent, the fleet's rows, the board's cards, the rail's
    /// projects and the settings sections.
    private var paletteEntries: [CommandPalette.Entry] {
        let snap = client.snapshot
        // Lead Agents' own sessions are listed by their conversations.
        let rows = (liveRows + finishedRows + abandonedRows)
            .filter { !isMissionSession($0.agent.sessionId) }
        let tiles = ProjectRailRules.tiles(onBoard: snap.board.projects,
                                           waiting: needs.projects,
                                           working: snap.agents.running.map(\.project),
                                           selected: board.projectFilter)
        return CommandPalette.entries(
            selected: selectedAgent?.nickname,
            agents: rows.map { CommandPalette.AgentFact(
                id: $0.agent.id, name: $0.agent.nickname,
                project: $0.agent.project, state: $0.category.title.lowercased()) }
                + conversationFacts,
            cards: snap.board.cards.map { CommandPalette.CardFact(
                id: $0.id, root: $0.root, title: $0.title,
                column: BoardColumn(rawValue: $0.column)?.title ?? $0.column,
                project: $0.project) },
            projects: tiles.map { CommandPalette.ProjectFact(name: $0.name, number: $0.number) },
            settings: SettingsSectionID.allCases.map { (id: $0.rawValue, title: $0.title) })
    }

    /// Lead Agents, the Chief Agent, the Delivery Agent, Support Agents and
    /// the Scout Agent by name, each opening its own conversation.
    private var conversationFacts: [CommandPalette.AgentFact] {
        let mission = client.snapshot.mission
        let agents = client.snapshot.agents
        let titles = MissionTabRules.titles(mainSession: mission.sessionId, tabs: mission.tabs) {
            agents.row(session: $0)?.0.name
        }
        return FleetMapPress.conversations(in: mission).map { tab, session in
            let row = agents.row(session: session)
            let label = MissionTabRules.label(tab, tabs: mission.tabs, mainName: mission.mainName,
                                              titles: titles)
            let nickname = row?.0.nickname ?? ""
            return CommandPalette.AgentFact(
                id: session, name: nickname.isEmpty ? label : nickname,
                project: missionPlace(for: tab).title + (nickname.isEmpty ? "" : " · \(label)"),
                state: row.flatMap { Category(rawValue: $0.1)?.title.lowercased() } ?? "",
                tab: tab)
        }
    }

    /// Run what the palette chose, once its sheet is gone. Every case is a
    /// verb this view already performs; the palette adds none.
    private func runPalettePending() {
        guard let action = palettePending else { return }
        palettePending = nil
        PanelUsage.shared.stamp(.palette)
        Trace.log("palette \(action)")
        switch action {
        case .intent(let intent):
            handle(intent)
        case .view(let name):
            if let place = WindowPlace(rawValue: name) {
                goPlace(place, via: .palette)
            } else {
                switch name {
                case "Board": goPlace(.board, via: .palette)
                case "Terminals": goPlace(.terminals, via: .palette)
                case "Inbox", "Needs you": openTopWaiting()
                case "Agents": goPlace(.sessions, via: .palette)
                case "Dashboard", "Map": goPlace(.dashboard, via: .palette)
                case "Chief": openChiefFromBanner(surface: "palette")
                default:
                    if let next = Tab(rawValue: name), Tab.tucked.contains(next) {
                        openPage(next)
                    }
                }
            }
        case .agent(let id):
            if let row = (liveRows + finishedRows + abandonedRows).first(where: { $0.agent.id == id }) {
                show(row)
            }
        case .conversation(let tab):
            // Closed since the list was drawn: stay, never the main one instead.
            if FleetMapPress.conversations(in: client.snapshot.mission).contains(where: { $0.tab == tab }) {
                openMissionTab(tab)
            }
        case .card(let id, let root):
            if let card = client.snapshot.board.cards.first(where: { $0.id == id && $0.root == root }) {
                board.openEditor(card, client: client)
            }
        case .project(let name):
            if name.isEmpty { board.clearProjectFilter() } else { board.soloProjectFilter(name) }
        case .moreProjects:
            ProjectRailRules.requestPicker()
        case .settings(let section):
            PanelUsage.shared.stampSettings(.palette)
            NotificationCenter.default.post(name: .panelOpenSettings,
                                            object: section.isEmpty ? nil : section)
        }
    }

}

/// The fleet rail's Inbox / Agents / Map switch: one glass capsule where glass
/// is on, the outlined box it always was where it is off.
private struct RailTabSwitchLook: ViewModifier {
    func body(content: Content) -> some View {
        GlassReader { on in
            if on {
                content
                    .clipShape(Capsule(style: .continuous))
                    .glassOnly(in: Capsule(style: .continuous), interactive: true)
            } else {
                content.overlay(Rectangle().strokeBorder(Theme.control, lineWidth: 1))
            }
        }
    }
}

/// Where the caret was before Find anything took it.
@MainActor
private final class CaretReturn {
    private weak var window: NSWindow?
    private weak var responder: NSResponder?

    func remember(_ window: NSWindow?) {
        self.window = window
        responder = window?.firstResponder
    }

    func restore() {
        let window = window
        let responder = responder
        DispatchQueue.main.async {
            if let window, let responder { window.makeFirstResponder(responder) }
        }
    }
}

/// What follows the terminal tabs: the menus' enabling of ⇧⌘W and ⌘W, and
/// the key monitor's knowing that a question is open.
private struct TerminalTabSync: ViewModifier {
    let closable: Bool
    let asking: Bool
    let keys: KeyRouter
    let publish: () -> Void

    func body(content: Content) -> some View {
        content
            .onChange(of: closable) { _, _ in publish() }
            .onChange(of: asking) { _, now in keys.tabQuestionOpen = now }
    }
}
