"""Static guard: every drawn tap target in the panel carries the pointing hand.

The panel draws nearly all of its controls itself, and a drawn control tells
AppKit nothing, so the arrow stays an arrow unless `.clickable()` is attached
(see `panel/Sources/BobPanel/Cursor.swift`). Two sweeps closed the gaps by
hand; this is the standing check so a third one is never needed.

It is a *lint*, not a behavioural test — cursor state cannot be asserted at
runtime from a test process. It therefore cannot catch: a `.clickable()`
attached to the wrong view in a stack (the text window is satisfied, the wrong
pixels track), a wrong gate (`.clickable(true)` on a permanently disabled
button), or a drawn control built with no marker line at all (a bare
`.gesture(DragGesture…)`). The manual hover checks in the plan are the other
half of the story.
"""

from pathlib import Path

PANEL = Path(__file__).resolve().parents[2] / "panel" / "Sources" / "BobPanel"

# A line carrying one of these is a *drawn* tap target: a button style the
# panel paints itself, a borderless menu, or a raw tap gesture. Native
# controls (segmented tabs, bordered buttons, text fields, pickers) keep the
# arrow deliberately and carry none of these markers.
MARKERS = (
    ".buttonStyle(.plain)",
    ".buttonStyle(.link)",
    ".buttonStyle(.borderless)",
    ".buttonStyle(AlarmOutline",
    ".buttonStyle(JumpRailStyle",
    ".menuStyle(.borderlessButton)",
    ".onTapGesture",
    # Native controls carry the hand too since 6 Dec 2026 ("every clickable
    # element on desktop shows the pointer"): a picker, a toggle and a
    # titled system button are presses like any drawn one.
    "Picker(\"",
    "Toggle(\"",
    "Button(\"",
)

# How far after the marker the hand may sit. House style puts `.clickable()`
# after the gesture/style it applies to; the farthest existing site is 21
# lines. A future site that puts it *before* its marker will false-fail — the
# fix is to move the modifier after it, not to widen this.
WINDOW = 25

HAND = (".clickable(", "TapToToggle")

# Deliberate exclusions, keyed by (filename, stripped line text) rather than
# line number, because line numbers drift. Cost of that key: a *second*
# identical line in the same file would ride the exception unseen. Accepted.
ALLOWED = {
    # The sidebar's project context menu: AppKit draws menu rows.
    ("WindowSidebar.swift", 'Button("Show Only") { board.soloProjectFilter(tile.name) }'),
    ("WindowSidebar.swift", 'Button("Hide from Sidebar") { hide(tile) }'),
    ("WindowSidebar.swift", 'Button("Open in Finder") {'),
    ("WindowSidebar.swift", 'Button("Copy Path") {'),
    ("WindowSidebar.swift", 'Button("Un-enrol…", role: .destructive) { askUnenrol(tile) }'),
    # A project's menu in Settings, and a sheet's folder menu.
    ("SettingsPages.swift", 'Button("Open Settings") { open(item) }'),
    ("SettingsPages.swift",
     'Button("Knowledge") { actions.handleCustom(.knowledge(root: item.root)) }'),
    ("SettingsPages.swift",
     'Button("Hard Rules") { actions.handleCustom(.hardRules(root: item.root)) }'),
    ("SettingsPages.swift",
     'Button("Manual Checks") { actions.handleCustom(.manualChecks(root: item.root)) }'),
    ("SettingsPages.swift", 'Button("Show in Finder") {'),
    ("SettingsPages.swift", 'Button("Un-enrol…", role: .destructive) {'),
    ("PairingView.swift", 'Button("", action: onClose)'),
    ("SettingsSecurityPage.swift", 'Button("Copy Row") { copy(picked) }'),
    ("SettingsSecurityPage.swift", 'Button("Show Only This Device") { log.only = one.source }'),
    ("SettingsSheets.swift", 'Button("Make a new folder for it") { form.folder = nil }'),
    ("SettingsSheets.swift", 'Button("Use a folder I already have…") {'),
    # Find anything's dimmed backdrop: a click outside closes, not a control.
    ("PanelView.swift", '.onTapGesture { closeFind() }'),
    # The no-work Delete is drawn through `weighted`, whose two branches each
    # carry their own `.clickable(enabled)` (a call site adds none).
    # The column background's full-surface cancel tap. Not a control — a hand
    # over the empty part of a column advertises a button that does not exist.
    ("BoardView.swift", ".onTapGesture { state.disarm() }"),
    # The typed loading line's skip. A status message, not a control: a hand
    # over it would promise a destination it does not have. Shared with the
    # phone byte-for-byte, where `.clickable()` does not exist anyway.
    ("AgentChatter.swift", ".onTapGesture { skipped = true }"),
    # The fleet rail divider's double click back to the standard width
    # (UI audit B4). A divider is dragged, not pressed: it wears the
    # left-right resize arrows (`.resizableHorizontally()`), never a hand.
    ("FleetRailLayout.swift", ".onTapGesture(count: 2) {"),
    # The same, between the Board and an agent beside it.
    ("BoardBeside.swift", ".onTapGesture(count: 2) { settle(WindowLayout.agentBeside) }"),
    # The plan gate's confirmation dialog: AppKit draws its buttons in its
    # own alert, where a SwiftUI overlay cannot reach (`.cursorAffordances`
    # is on them for the rest of the tree's sake).
    # Right-click menu items: a menu row is not under the pointer's cursor.
    ("ProjectPicker.swift", 'Button("Show only \\(row.name)") { board.soloProjectFilter(row.name); close() }'),
    ("ProjectPicker.swift", 'Button("Hide from this list") { setShown(row, show: false) }'),
    # The board tile's epic menu (`docs/epics.md`): menu rows again.
    # The board tile's Done and Start sit inside `weighted(…)`, which wears
    # `.clickable(enabled)` itself — above the marker, out of the window.
    # So does the tile's Answer (13 Dec 2026): it opens the card window.
    # The settings window's zero-size keyboard-shortcut buttons: nothing is
    # drawn, so there is nothing to point at.
    ("SettingsView.swift", 'Button("", action: press)'),
    # The Library's right-click and ⋯ rows, and the order picker inside its
    # menu: AppKit draws menu rows.
    ("LibraryReaders.swift", 'Button("File Follow-ups as Cards", action: fileAll)'),
    ("LibraryReaders.swift", 'Button("Show on Board", action: showOnBoard)'),
    ("LibraryReaders.swift", 'Button("Copy Path") { LibraryFiles.copy(path) }'),
    ("LibraryReaders.swift", 'Button("Show in Finder") { LibraryFiles.showInFinder(path) }'),
    ("LibraryView.swift", 'Picker("Order", selection: $sortRaw) {'),
}


def _sites():
    """Every marker site in the panel, as (file, lineno, text, has_hand)."""
    out = []
    for path in sorted(PANEL.glob("*.swift")):
        if path.name == "Cursor.swift":  # defines the machinery
            continue
        lines = path.read_text().splitlines()
        for i, line in enumerate(lines):
            if not any(m in line for m in MARKERS):
                continue
            window = "\n".join(lines[i : i + WINDOW])
            out.append(
                (path.name, i + 1, line.strip(), any(h in window for h in HAND))
            )
    return out


def test_every_drawn_tap_target_carries_the_pointing_hand():
    missing = [
        f"{name}:{lineno}: {text}"
        for name, lineno, text, has_hand in _sites()
        if not has_hand and (name, text) not in ALLOWED
    ]
    assert not missing, (
        "Drawn tap targets with no pointing hand — add `.clickable(…)` within "
        f"{WINDOW} lines, or record the exclusion in ALLOWED:\n"
        + "\n".join(missing)
    )


def test_allow_list_entries_still_exist():
    """A removed site must take its exception with it, not leave it to rot."""
    seen = {(name, text) for name, _, text, _ in _sites()}
    stale = sorted(ALLOWED - seen)
    assert not stale, f"ALLOWED entries no longer match any line: {stale}"


def test_scanner_still_sees_markers():
    """A rename of `.clickable` or a marker drift must fail loudly, not go
    vacuous."""
    sites = _sites()
    assert len(sites) >= 25, f"only {len(sites)} marker sites found"
    assert sum(1 for s in sites if s[3]) >= 25


def test_cursor_modifier_still_exists():
    assert "func clickable(" in (PANEL / "Cursor.swift").read_text()


def test_covered_board_turns_cursor_affordances_off():
    # History covers the board the same way a detail does, so the affordance
    # follows `boardCovered`, not only an open detail.
    # The dashboard covers board, detail and rail at once, so their hands go
    # dark under it — and before its overlay, which keeps its own.
    text = (PANEL / "PanelView.swift").read_text()
    assert ".cursorAffordances(!boardCovered && !dashboardOpen)" in text
    assert "case .detail: return !agentBesideBoard" in text
    assert "case .history: return true" in text
    covered = text.index(".cursorAffordances(!dashboardCovers)")
    assert covered < text.index("dashboard(", covered + 1)


def _method_body(src, signature):
    start = src.index(signature)
    brace = src.index("{", start)
    depth = 0
    for i, ch in enumerate(src[brace:], brace):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[start : i + 1]
    raise AssertionError(f"unclosed method {signature!r}")


def test_relayout_decides_whether_to_rebuild_the_tracking_area():
    src = (PANEL / "Cursor.swift").read_text()
    assert "CursorAffordance.live(requested:" in src
    assert "CursorTracking.onRelayout(" in src
    body = _method_body(src, "override func updateTrackingAreas()")
    assert "CursorTracking.onRelayout" in body
    assert "case .rebuild:" in body
    assert body.index("CursorTracking.onRelayout") < body.index("rebuildTrackingArea()")


def test_clickable_call_sites_stay_inside_the_budget():
    count = 0
    for path in sorted(PANEL.glob("*.swift")):
        if path.name == "Cursor.swift":
            continue
        count += path.read_text().count(".clickable(")
    # 2026-09-06 the tree held 91; the dirty checkout this plan landed on
    # already sits at 97 (BoardCardSheet, LifecycleReportView and others
    # this plan does not touch). 2026-09-14 the access-log window and the
    # Inbox's two alert buttons took it past 110. 2026-09-25 the Prep row's
    # batch refine added four drawn buttons (the card's tick box, SELECT,
    # the batch verb and CANCEL — each gated, each owed its hand by
    # `test_every_drawn_tap_target_carries_the_pointing_hand`) to a tree
    # already at 120. 2026-09-25 again, the usability pass drew Stop and
    # Delete as buttons (`StopBar`, `DeleteBar`) and the brand bar's keys
    # chip, taking a tree at 124 to 127; the plan measured 130 and set 150
    # for the concurrent sessions building beside it
    # (`plans/2026-09-25-usability-accessibility-pass.md`). The ceiling is a
    # budget, not a target. 2026-11-28 the Done column's Review & merge all
    # drew two (the verb and its Cancel) on a tree at 149: 155.
    # 2026-11-30 the Terminals view (its chip, project and session tabs and
    # close), Comm's terminal tabs (tab, +, close) and the rail's ⋯ menu
    # took a tree at 155 to 163, and the Files view's file rows, git switch
    # and refresh to 166: 170. 2026-12-05 Comm's chat (its send, ask,
    # chips, steps, new-messages pill and the terminal/chat flip) took a
    # tree at 168 to 174: 180. 2026-12-05 the pages pass
    # (`plans/2026-12-05-pages-usability.md`): the shared page column header
    # (Refresh, ‹ Board), Review's grade ticks, terminal fold and ‹ Board,
    # Reports' Open card and Worktrees' project menu took a tree at 177 to
    # 183: 190. 2026-12-06 the UI audit (`plans/2026-12-06-ui-audit-pass.md`):
    # the inline `[Cancel] [Verb]` confirmation pair and the 5-second Undo on
    # the board tile (B2), the `Start ▾` menu (F6), the heading's `+` and
    # `⋯` (B6), the card window's `⋯` and the empty-state action took a tree
    # at 183 to 192: 200. The audit's repair drew Lead Agents' End and
    # extra-tab Close as inline pairs (two confirming verbs, each owed its
    # hand), taking a tree at 200 to 202: 210. 2026-12-06 the live dashboard
    # (`plans/2026-12-06-dashboard-live-control.md`): Decide now's "N more
    # waiting in other projects" line, the lists' "show all N" foot and the
    # top bar's ‹ back-to-dashboard arrow took a tree already at 212 to 215:
    # 225. 2026-12-06 "every clickable element on desktop shows the
    # pointer": the native pickers, toggles and titled system buttons in
    # sheets, row bars and settings took a tree at 225 to 256: 270.
    # 2026-12-13 the dashboard's resources box (who uses the CPU and the
    # memory): one press per row, opening that agent, took 270 to 271.
    # 2026-12-13 the Autopilot page (`plans/2026-12-13-autopilot-page.md`):
    # a goal in its list, a card row and the Open card links took 271 to 274.
    # 2026-12-13 Fix with an agent on its Trouble section took 274 to 275.
    # 2026-12-13 the chat's connection strip drew its Retry button: 276.
    # 2026-12-13 the composer's "..." menu, a picture tile's remove button and
    # a completion popover row (`CommCompletion.swift`) took 277 to 280.
    # 2026-12-13 the chat's copy row (copy, copy markdown) and a code block's
    # copy glyph (`Markdown.swift`, byte-pinned with the phone): 280 to 283.
    # 2026-12-13 the board's FILTER menu and its chips (`BoardView.swift`,
    # `docs/card-sources.md`): 282 to 284.
    # 2026-12-13 the card's bug-report block (`docs/agent-issues.md`: the
    # GitHub link, Open as GitHub issue and its Publish / Cancel pair) took
    # a tree at 284 to 288 (merge of both branches).
    # 2026-12-13 the card window's header leads with Review & merge or Fix
    # on a Done card whose branch is off main (`CardSections.nextAction`):
    # 288 to 290.
    # 2026-12-13 notes on a card's changed lines (`DiffNotesView.swift`: a
    # changed line, a held note's remove glyph; the card window's send
    # button): 290 to 293.
    # 2026-12-13 merge of main: a reviewed one-way SHIP leads with Merge
    # (`CardMerge.swift`, gated on the verb in flight): 293 to 294.
    # 2026-12-16 the Scouting page (`ScoutingPane.swift`: the Add and the
    # Create plans, Delete and Clear presses, a tick, a pending row, a planned
    # chip and the steps toggle): 294 to 302; 303 on 16 Dec 2026 for the card
    # window's no-work Delete.
    # 2026-12-16 the card window's Waits on rows gained an Open link to the
    # card waited on (`DependencyEditor.swift`): one more.
    # 2026-12-16 the Scouting page's pages fold under a heading that opens
    # on a click (`ScoutingPane.swift`'s `sourceView`): 304 to 305.
    # 2026-12-16 each scouted page's heading gained Source (opens the
    # article in the browser) and Delete page: 305 to 307.
    # 2026-12-17 a finished agent's Dismiss button on the detail pane
    # (`ProcessTable.swift`, `plans/2026-12-13-dismiss-finished-agents.md`):
    # 307 to 308.
    # 2026-12-17 the board's paused-project banner (`MergeTripBanner.swift`):
    # its Resume button, gated on the press in flight: 308 to 309 (merge of
    # both branches).
    # 2026-12-17 the talk bubble's × and Open Comm (`TalkWindows.swift`,
    # `docs/comm-composer.md`): 309 to 311.
    # 2026-12-17 Retry under a refusal that says "this changed" or "busy right
    # now" (`BoardCardView.swift`'s tile, `BoardCardSheet.swift`'s footer;
    # `plans/2026-12-14-cut-conflict-refusals-phone-panel.md`): 311 to 313
    # (merge of both branches).
    # 2026-12-17 the card screen's "Run with a partner" checkbox, which is
    # disabled (and drawn without the pointer) on a card that is not a Claude
    # card (`BoardCardSheet.swift`, `plans/2026-12-17-card-runs-as-pair.md`):
    # 313 to 314 (merge of both branches).
    # 2026-12-17 the session row's Delete card & close terminal button, on a
    # planning terminal that found nothing to plan (`RowBars.swift`): 314 to
    # 315.
    # 2026-12-19 the dashboard's project picker, which stands in for the rail
    # the dashboard covers (`DashboardView.swift`): 315 to 316.
    # 2026-12-19 Lead Agents' Settings proposal strip: Apply and
    # Dismiss (`SettingProposalBar.swift`,
    # `plans/2026-12-17-settings-by-asking-mission-control.md`): 316 to 318.
    # 2026-12-19 the Autopilot page's Keep going for a week button on a
    # standing loop (`AutopilotPane.swift`, `docs/standing-loops.md`),
    # gated on the press in flight: 318 to 319.
    # 2026-12-17 the Pilot lessons page's Save, Show and Restore
    # (`PilotLessonsPage.swift`, `plans/2026-12-17-pilot-lessons.md`): 319 to
    # 322.
    # 2026-12-19 the Hard rules window's Refresh, the goal tile's rules line
    # and the card window's, composer's and tick's See the rules
    # (`HardRulesWindow.swift`, `plans/2026-12-18-show-which-rules-are-
    # enforced.md`): 322 to 325.
    # 2026-12-19 the chat's control room: an agent banner's monitor opens
    # the full banner (`Markdown.swift`'s `AgentBannerMonitor`): 325 to 326.
    # 2026-12-19 the local model: Test speed on the dashboard's local-model
    # box, the new-terminal sheet's Run on menu and the goal card's Steps run
    # on picker (`docs/local-model.md`): 326 to 329.
    # 2026-12-19 the Local tile's own model picker under the assistant row
    # (`BoardCardSheet.localModelField`, `docs/local-model.md`): 329 to 330.
    # 2026-12-19 a file an agent sends the person, drawn in the chat: the
    # picture and the file row each open it (`CommSentFiles.swift`): 330 to 332.
    # 2026-12-19 Switch to local model beside Low priority (`SwitchLocalBar`):
    # 332 to 333.
    # 2026-12-20 REVIEW & MERGE ALL's Stop after this one
    # (`DeployGroupView.swift`): 333 to 334.
    # 2026-12-20 Comm's + choice: Claude and Local under the strip
    # (`MissionTerminalColumn.addChoice`, `docs/local-model.md`): 334 to 336.
    # 2026-12-20 the Chief Agent: his banner, his own question's Answer in his
    # conversation on the Chief tab (`ChiefBanner`, `ChiefOwnQuestion`) and
    # the Chief tab's answer rows that landed the same day: 336 to 340.
    # 2026-12-20 the card's Reopen word beside each recorded decision
    # (`BoardCardSheet.decisionsSection`): 340 to 341.
    # 2026-12-20 the native blocks' text / block switch
    # (`MarkdownBlockSwitch`, `docs/agent-pack.md`): 341 to 342.
    # 2026-12-21 the Chief Agent chat's hold-to-talk microphone
    # (`ChiefTalkButton`, `docs/comm-composer.md`): 342 to 343.
    # 2026-12-21 the Chief Agent chat's Stop reading button
    # (`MissionChatPane`, `docs/comm-composer.md`): 343 to 344.
    # 2026-12-21 the top bar's speed-up Stop (`SpeedUpPill`,
    # `docs/speed-up.md`): 344 to 345.
    # 2026-12-21 the fold row of Dark Army's own lines (`foldRow`,
    # `docs/comm-composer.md`): 345 to 346.
    # 2026-12-22 the Chief Agent's question queue replaces his pop-ups: each
    # queued ask's Answer in chat, Dismiss and Send, the group's answer-all
    # and the option buttons (`ChiefQueue.swift`, `docs/chief-agent.md`),
    # less the two pop-up buttons it removes: 346 to 349.
    # 2026-12-22 the queue's Snooze menu, Bring back now, the several-part
    # option buttons and their one Send answers (`ChiefQueue.swift`,
    # `docs/chief-agent.md`): 349 to 352.
    # 2026-12-22 the Deploy row's Open the failed check link
    # (`docs/deploy.md`): 352 to 353.
    # 2026-12-22 the chat cards' one shared button (`ChatCardButton`,
    # `docs/comm-composer.md`): 353 to 354.
    # 2026-12-22 a page link's Open copy and Copy my accounts' emails
    # (`PageCopyRow`, `docs/launch-accounts.md`): 354 to 356.
    # 2026-12-22 a queued item's one Open button, its link or its card
    # (`ChiefQueue.swift`, `docs/chief-agent.md`): 356 to 358.
    # 2026-12-22 the away link's outage line at the top of the panel
    # (`AwayLinkBanner`, `docs/transport-contract.md`): 358 to 359.
    # 2026-12-22 the large picture over the panel: the picture itself (full
    # size and back), Open in Preview and close (`ChatPictureViewer.swift`):
    # 359 to 362.
    # 2026-12-23 the new look: one in the shared press chrome every new
    # control wears (`LookControls.swift`) and one on the New look page's
    # switch: 362 to 364.
    # 2026-12-23 the top bar's view menu, which stands in for the segments on
    # a bar too narrow for them (`BrandBar.viewMenu`): 364 to 365. The same
    # bar's glyph form of Rebuild (`RebuildButton.compact`): 365 to 366.
    # And its one-glyph speed-up Stop (`SpeedUpPill.glyph`): 366 to 367.
    # 2026-12-24 another pass on a finished card (`BoardCardSheet.swift`):
    # the waiting words' Edit and Remove, and the box's Cancel and its one
    # button: 367 to 371.
    # 2026-12-25 reading aloud removed (the chat's Stop reading goes) and the
    # talk bubble's two presses moved to the new look's shared press chrome
    # (`TalkWindows.swift`): 371 to 368.
    assert 80 <= count <= 368, (
        f"{count} .clickable( call sites outside Cursor.swift; "
        "the ceiling is a budget, not a target"
    )


def test_board_presentations_turn_cursor_affordances_back_on():
    board = (PANEL / "BoardView.swift").read_text()
    # The drafts sheet; a card's questions are the shared pop-up, which
    # brings its own.
    assert board.count(".cursorAffordances(true)") >= 1
    drafts = (PANEL / "DraftsSheet.swift").read_text()
    assert drafts.count(".cursorAffordances(true)") >= 1

