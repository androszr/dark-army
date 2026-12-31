import Foundation

/// The panel's own usage notes (`docs/analytics.md`): which view is on screen
/// and for how long, how it was reached, which verbs are sent and from where,
/// how the composer ends, which Settings page is open, and where the panel
/// fails.
///
/// Rules this type keeps:
/// - **Measured at the moment of change.** A dwell is `clock()` minus a stored
///   start when a view is left. No timer, no poll, no `TimelineView`.
/// - **Properties are enums, integers and bools.** Never a card title, project
///   name, session id, path, branch, model or anything typed. The daemon's
///   allow-list (`panel_analytics.PANEL_EVENTS`) drops whatever it does not
///   know, so a later mistake cannot leak one.
/// - **Origin rides a one-second stamp**, never a parameter on a pinned
///   function: the key router, the palette and the banner stamp the way a
///   press arrived, and the next change within a second reads it.
/// - **It sends through `PanelAnalytics` only** (no network code of its own).
///   Test seams: `init(clock:sink:)`.
@MainActor
final class PanelUsage {
    static let shared = PanelUsage()

    typealias Sink = (String, [String: Any]) -> Void

    private let clock: () -> Date
    private let sink: Sink?

    init(clock: @escaping () -> Date = Date.init, sink: Sink? = nil) {
        self.clock = clock
        self.sink = sink
    }

    private func track(_ event: String, _ props: [String: Any]) {
        if let sink { sink(event, props) } else { PanelAnalytics.track(event, props) }
    }

    private var now: Date { clock() }

    // MARK: stamps

    private var stamped: (via: PanelVia, at: Date)?
    private var shownStamp: (how: WindowShownHow, at: Date)?
    private var hiddenStamp: (how: WindowHiddenHow, at: Date)?
    private var settingsStamp: (via: SettingsVia, at: Date)?

    /// How the next screen change was reached.
    func stamp(_ via: PanelVia) { stamped = (via, now) }
    func stampShown(_ how: WindowShownHow) { shownStamp = (how, now) }
    /// `ifUnset`: a plain default (stdin's `hide`) that never overwrites a
    /// reason a press already gave (the jump's, a moment ago).
    func stampHidden(_ how: WindowHiddenHow, ifUnset: Bool = false) {
        if ifUnset, let hiddenStamp, now >= hiddenStamp.at,
           now.timeIntervalSince(hiddenStamp.at) <= 2 { return }
        hiddenStamp = (how, now)
    }
    func stampSettings(_ via: SettingsVia) { settingsStamp = (via, now) }

    /// How the last press arrived, or nil once a second has passed.
    func freshStamp() -> PanelVia? {
        guard let stamped, now >= stamped.at,
              now.timeIntervalSince(stamped.at) <= PanelUsageRules.stampSeconds
        else { return nil }
        return stamped.via
    }

    // MARK: screens

    private var screen: PanelScreen?
    private var rail: PanelRail = .agents
    private var previous: PanelScreen = .other
    private var enteredVia: PanelVia = .launch
    private var dwellStart: Date?
    private var arrowMoves = 0
    private var everShown = false

    // What the panel draws, as `PanelView` and `AgentDetailPane` report it.
    // The screen is derived from these, never held as a second navigation
    // state.
    private var dashboardOpen = false
    private var pane: RailLayout.LeftPane = .board
    private var detailTabShown: DetailTab = .summary
    private var library: PanelScreen = .reports
    private var lessons = false
    private var terminalsMission = false
    private var terminalsGit = false
    private var scout = false
    private var chiefQueuePage = false
    private var chiefQueueRail = false
    private var railTab = "Agents"
    private var railHidden = false

    /// `PanelView`'s view of what is on show changed.
    func navigation(dashboardOpen: Bool, pane: RailLayout.LeftPane,
                    terminalsMission: Bool, terminalsGit: Bool,
                    railTab: String, railHidden: Bool, scout: Bool = false,
                    chiefQueuePage: Bool = false, chiefQueueRail: Bool = false) {
        self.scout = scout
        self.chiefQueuePage = chiefQueuePage
        self.chiefQueueRail = chiefQueueRail
        self.dashboardOpen = dashboardOpen
        self.pane = pane
        self.terminalsMission = terminalsMission
        self.terminalsGit = terminalsGit
        self.railTab = railTab
        self.railHidden = railHidden
        recompute()
    }

    /// The agent detail's tab, as drawn.
    func detailTab(_ tab: DetailTab) {
        guard tab != detailTabShown else { return }
        detailTabShown = tab
        recompute()
    }

    /// Which Library source is on show: each is its own screen.
    func librarySource(_ screen: PanelScreen) {
        guard screen != library else { return }
        library = screen
        if pane == .reports { recompute() }
    }

    /// The Autopilot page shows the pilots' lessons, a screen of its own.
    func autopilotLessons(_ shown: Bool) {
        guard shown != lessons else { return }
        lessons = shown
        if pane == .autopilot { recompute() }
    }

    private func recompute() {
        show(screen: PanelUsageRules.screen(
                dashboardOpen: dashboardOpen, pane: pane,
                detailTab: detailTabShown, terminalsMission: terminalsMission,
                terminalsGit: terminalsGit, library: library, lessons: lessons,
                chiefQueue: chiefQueuePage),
             rail: PanelUsageRules.rail(tab: railTab, hidden: railHidden,
                                        chiefQueue: chiefQueueRail))
    }

    /// The pair on show changed (or was first drawn). Emits the pair being
    /// left; a dwell under a second is not sent.
    func show(screen newScreen: PanelScreen, rail newRail: PanelRail) {
        guard let current = screen else {
            screen = newScreen
            rail = newRail
            enteredVia = .launch
            dwellStart = isAway ? nil : now
            arrowMoves = 0
            return
        }
        if current == newScreen && rail == newRail { return }
        let ended = current != newScreen ? "screen" : "rail"
        let lasted = dwellStart.map { now.timeIntervalSince($0) }
        closeDwell(ended: ended)
        // A click-through is not a place the person was: it never becomes
        // the next view's `previous`.
        if current != newScreen, (lasted ?? PanelUsageRules.minimumDwell) >= PanelUsageRules.minimumDwell {
            previous = current
        }
        screen = newScreen
        rail = newRail
        enteredVia = PanelUsageRules.via(stamp: stamped, now: now)
        dwellStart = isAway ? nil : now
        arrowMoves = 0
    }

    private var isAway = false

    /// The window went away (put away, or covered past the grace): the dwell
    /// ends and nothing counts until it is back.
    func away() {
        isAway = true
        closeDwell(ended: "away")
    }

    /// The window is back: a new dwell opens, reached by `return` unless a
    /// banner or the like stamped it.
    func back() {
        isAway = false
        guard screen != nil, dwellStart == nil else { return }
        enteredVia = freshStamp() == .banner ? .banner : .return
        dwellStart = now
        arrowMoves = 0
    }

    private func closeDwell(ended: String) {
        guard let screen, let start = dwellStart else { return }
        dwellStart = nil
        let seconds = now.timeIntervalSince(start)
        guard seconds >= PanelUsageRules.minimumDwell else { return }
        track("panel_screen_viewed", [
            "screen": screen.rawValue,
            "previous": previous.rawValue,
            "rail": rail.rawValue,
            "via": enteredVia.rawValue,
            "ended": ended,
            "duration_seconds": PanelUsageRules.clampSeconds(seconds, max: 3600),
            "arrow_moves": min(arrowMoves, 10000),
        ])
    }

    // MARK: the window

    private var windowStart: Date?

    /// The window came on screen from away. Nothing for a show of a panel
    /// already on screen (the caller checks `seen`).
    func windowShown(how: WindowShownHow? = nil) {
        // Still counted open (covered past the grace, not hidden): no second
        // shown event; the screen dwell resumes.
        if windowStart != nil { back(); return }
        let cold = !everShown
        var resolved = how ?? .other
        if how == nil, let shownStamp, now >= shownStamp.at,
           now.timeIntervalSince(shownStamp.at) <= 2 {
            resolved = shownStamp.how
        }
        if cold { resolved = .launch }
        everShown = true
        windowStart = now
        track("panel_window_shown", ["how": resolved.rawValue, "cold": cold])
        back()
    }

    /// The window was put away. The screen dwell closes first.
    func windowHidden(how: WindowHiddenHow? = nil) {
        away()
        outageStart = nil
        lastConnected = nil
        guard let start = windowStart else { return }
        windowStart = nil
        var resolved = how ?? .other
        if how == nil, let hiddenStamp, now >= hiddenStamp.at,
           now.timeIntervalSince(hiddenStamp.at) <= 2 {
            resolved = hiddenStamp.how
        }
        track("panel_window_hidden", [
            "how": resolved.rawValue,
            "duration_seconds": PanelUsageRules.clampSeconds(
                now.timeIntervalSince(start), max: 86400),
        ])
    }

    // MARK: the card window

    /// The open cards' windows: since when, on which column, how many verbs.
    private var cardsOpen: [String: (start: Date, column: String, verbs: Int)] = [:]

    func cardWindowOpened(_ id: String, column: String?) {
        cardsOpen[id] = (now, PanelUsageRules.column(column), 0)
    }

    /// One of the card window's own keys did something.
    func shortcutUsed(_ name: String) {
        track("panel_shortcut_used", ["shortcut": name])
    }

    /// `tabsSeen` is how many of the three tabs were shown.
    func cardWindowClosed(_ id: String, tabsSeen: Int = 1, messagesShown: Bool = false,
                          unsentKept: Bool = false) {
        guard let open = cardsOpen.removeValue(forKey: id) else { return }
        track("card_window_closed", [
            "column": open.column,
            "duration_seconds": PanelUsageRules.clampSeconds(
                now.timeIntervalSince(open.start), max: 3600),
            "verbs": min(open.verbs, 100),
            "tabs_seen": min(max(tabsSeen, 1), 3),
            "messages_shown": messagesShown,
            "unsent_kept": unsentKept,
        ])
    }

    // MARK: verbs and keys

    /// A card verb was **sent** (never armed or cancelled).
    /// `working` is the card's `being_worked`, sent with Done alone.
    func cardVerb(_ verb: CardVerbEvent, via: CardVia, column: String?,
                  source: String = "", working: Bool? = nil) {
        // The window in front is the one pressed in.
        if via == .cardWindow, let id = CardWindowFront.shared.id ?? cardsOpen.keys.first,
           cardsOpen[id] != nil {
            cardsOpen[id]?.verbs += 1
        }
        var properties: [String: Any] = [
            "verb": verb.rawValue,
            "via": via.rawValue,
            "column": PanelUsageRules.column(column),
            // Who added the card (`BoardFacets.eventSource`): `card_source`,
            // because the wrapper's own `source` property is the surface.
            "card_source": BoardFacets.eventSource(source),
        ]
        if verb == .done, let working { properties["working"] = working }
        track("card_verb_pressed", properties)
    }

    /// An agent verb was sent. `via` is the key or the palette when one
    /// stamped it a moment ago, else a button.
    func sessionVerb(_ verb: SessionVerb, via explicit: SessionVia? = nil) {
        var via = explicit ?? .button
        if explicit == nil {
            switch freshStamp() {
            case .key: via = .key
            case .palette: via = .palette
            default: break
            }
        }
        track("session_verb_pressed", ["verb": verb.rawValue, "via": via.rawValue])
    }

    /// One key intent, before the view acts. Arrows are counted into the
    /// open dwell; every other intent is a named shortcut.
    func key(_ intent: TriageIntent) {
        stamp(.key)
        guard let name = PanelUsageRules.shortcut(for: intent) else {
            arrowMoves += 1
            return
        }
        track("panel_shortcut_used", ["shortcut": name])
    }

    /// A key of the board (`BoardKeys`).
    func boardKey(_ action: BoardKeys.Action) {
        stamp(.key)
        if let name = BoardKeys.analytics(action) {
            track("panel_shortcut_used", ["shortcut": name])
        } else if case .move = action {
            arrowMoves += 1
        }
    }

    // MARK: the composer

    private var composerStart: Date?
    private var composerResumed = false
    private var composerWasPrepared = false
    private var composerFailedSaves = 0

    func composerOpened(resumed: Bool) {
        composerStart = now
        composerResumed = resumed
        composerWasPrepared = false
        composerFailedSaves = 0
    }

    func composerPrepared() {
        if composerStart != nil { composerWasPrepared = true }
    }

    func composerSaveRefused() {
        if composerStart != nil { composerFailedSaves = min(composerFailedSaves + 1, 20) }
    }

    func composerSaved() { finishComposer(outcome: "saved") }

    /// The composer closed without a save. Only while the clock is set, so
    /// the `closeEditor()` a save runs afterwards says nothing.
    func composerClosed(kept: Bool) {
        finishComposer(outcome: kept ? "kept_draft" : "left")
    }

    private func finishComposer(outcome: String) {
        guard let start = composerStart else { return }
        composerStart = nil
        track("panel_composer_closed", [
            "outcome": outcome,
            "prepared": composerWasPrepared,
            "resumed": composerResumed,
            "failed_saves": composerFailedSaves,
            "duration_seconds": PanelUsageRules.clampSeconds(
                now.timeIntervalSince(start), max: 3600),
        ])
    }

    // MARK: Settings

    private var settingsStart: Date?
    private var settingsSectionRaw = "general"
    private var settingsEnteredVia: SettingsVia = .open

    func settingsOpened(section: String) {
        settingsClosed()
        settingsStart = now
        settingsSectionRaw = section
        settingsEnteredVia = .open
        if let settingsStamp, now >= settingsStamp.at,
           now.timeIntervalSince(settingsStamp.at) <= PanelUsageRules.stampSeconds {
            settingsEnteredVia = settingsStamp.via
        }
        settingsStamp = nil
    }

    /// The section changed while the window is open.
    func settingsSection(_ section: String) {
        guard settingsStart != nil, section != settingsSectionRaw else { return }
        closeSettingsSection()
        settingsStart = now
        settingsSectionRaw = section
        var via = SettingsVia.sidebar
        if let settingsStamp, now >= settingsStamp.at,
           now.timeIntervalSince(settingsStamp.at) <= PanelUsageRules.stampSeconds {
            via = settingsStamp.via
        }
        settingsEnteredVia = section == "search" ? .search : via
    }

    func settingsClosed() {
        closeSettingsSection()
        settingsStart = nil
    }

    private func closeSettingsSection() {
        guard let start = settingsStart else { return }
        track("settings_section_viewed", [
            "section": settingsSectionRaw,
            "via": settingsEnteredVia.rawValue,
            "duration_seconds": PanelUsageRules.clampSeconds(
                now.timeIntervalSince(start), max: 3600),
        ])
    }

    /// A Settings control was used. A pick's or action's value is never read.
    func settingChanged(_ action: String?, control: SettingControl, on: Bool? = nil,
                        from place: SettingPlace = .settings,
                        choice: String? = nil) {
        var props: [String: Any] = [
            "setting": PanelUsageRules.identifier(action) ?? "other",
            "control": control.rawValue,
            "where": place.rawValue,
        ]
        if control == .toggle, let on { props["on"] = on }
        if let choice { props["choice"] = choice }
        track("setting_changed", props)
    }

    // MARK: undo

    /// Undo took back a held press before it was sent.
    func undoPressed(_ action: UndoAction) {
        track("panel_undo_pressed", ["action": action.rawValue])
    }

    // MARK: failures

    private var throttle = PanelUsageRules.Throttle()
    private var outageStart: Date?
    private var lastConnected: Bool?
    private var failedAtOutageStart = 0

    /// A write was turned down or got no answer. `track_event` itself is never
    /// reported, or a dead daemon would multiply events.
    func requestFailed(kind: String?, code: Int, refusal: String = "") {
        guard kind != "track_event" else { return }
        report(kind: PanelUsageRules.identifier(kind) ?? "other", write: true,
               code: code, refusal: refusal)
    }

    func readFailed(_ kind: PanelReadKind, code: Int) {
        report(kind: kind.rawValue, write: false, code: code)
    }

    private func report(kind: String, write: Bool, code: Int, refusal: String = "") {
        let reason = PanelUsageRules.reason(status: code).rawValue
        // The kind of refusal the Mac named (`refusals.CODES`) on a 409;
        // `none` otherwise. `reason: conflict` keeps meaning "answered 409".
        let split = code == 409 ? RefusalRecovery.code(refusal) : "none"
        guard throttle.allow("\(kind):\(reason):\(split)", now: now) else { return }
        track("panel_request_failed", ["kind": kind, "write": write,
                                        "reason": reason, "refusal": split])
    }

    // MARK: retry and merge

    /// Retry was pressed under a refusal on a card.
    func retryPressed(kind: String?, refusal: String) {
        track("panel_retry_pressed", [
            "kind": PanelUsageRules.identifier(kind) ?? "other",
            "refusal": RefusalRecovery.code(refusal)])
    }

    /// A guarded Save met a concurrent change: `merged`, `collided` or
    /// `refused_again`.
    func saveMerged(_ outcome: String) {
        track("card_save_merged", ["outcome": outcome])
    }

    /// The daemon's reachability changed. A gap starts only while the panel
    /// is on screen; a put-away panel's closed stream is not an outage.
    func connection(connected: Bool, visible: Bool) {
        defer { lastConnected = connected }
        if connected {
            guard let start = outageStart else { return }
            outageStart = nil
            track("panel_connection_restored", [
                "duration_seconds": PanelUsageRules.clampSeconds(
                    now.timeIntervalSince(start), max: 86400),
                "failed": min(max(throttle.suppressed - failedAtOutageStart, 0), 10000),
            ])
        } else if lastConnected == true, visible, outageStart == nil {
            outageStart = now
            failedAtOutageStart = throttle.suppressed
        }
    }
}
