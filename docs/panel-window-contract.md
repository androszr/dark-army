# Panel window contract

This is the full statement of how `BobPanel` behaves as a macOS window: who owns it, how it leaves, where it is placed, how it is sized and scaled, how settings
are built, and what the keyboard and the pointer do. `CLAUDE.md` restates the invariants and names the tests; the argument and the detail live here. What the
window *draws* — the rail, the board, the inbox, the detail pane — is `CLAUDE.md`'s own `### Panel` section.

## Exactly one panel, owned by someone

`Lifecycle.swift` enforces **exactly one panel, owned by someone**: it quits when `getppid() == 1` (an orphan still holds `panel.pid` and an SSE slot), a
`--hidden` instance evicts the pid in `~/.dark-army/panel.pid` (verified via `proc_pidpath` first), and EOF on stdin quits when stdin is a **pipe or socket**
rather than when `--hidden` was passed.

## It can actually leave

`NSApplication.terminate` is a *request*, and with an **attached sheet** AppKit bails out above `applicationShouldTerminate`. Two of the four quit paths are
escalated from outside (`PanelProcess.quit()` follows with `.kill()`, `PanelLock.claim` SIGTERMs then SIGKILLs a stale holder); the **orphan watchdog has nobody
behind it**, so `PanelExit` splits the departure.

`requested` (stdin `quit`, stdin EOF, the app-menu Quit) ends every attached sheet first with `NSWindow.endSheet(_:)` — **synchronous** where clearing the
SwiftUI `.sheet(item:)` binding is not — then asks, with a one-second `.common`-mode backstop under `PanelProcess.quit()`'s 2s wait. `now` is the watchdog's
route: a `Trace` line, `PanelLock.release()` by hand because `applicationWillTerminate` will not run, then `_exit`.

Sheet-detaching is private to `PanelExit` and legal **only** on a path ending in process death. An open `NSMenu` starves the main thread and is *not* addressed.

## The window's frame

`WindowScaffold` arranges, and decides nothing: a glass sidebar (`WindowSidebar`) down the left with the window's three buttons inside its top, a toolbar row
(`WindowToolbar`), the banners (`WindowBanners`), the place's content, the Chief Agent's column and the one held press's Undo toast. The window carries an empty
unified `NSToolbar` only so the three buttons stand level with that row. Its floor is **960 by 600** logical points (`WindowLayout`, `PanelPlacement`), and
every limit is there: below 1100 the column floats over the page (starts closed, never saved, Escape or ⌥⌘0 closes it), below 1000 the sidebar folds to icons,
and a toolbar narrower than 760 keeps one ring and drops *More*. A resize redraws the frame only when a limit is crossed. Where this section and an older one
below disagree about the top bar, the project rail or the fleet rail, this one is current.

**One owner of the place.** `WindowNav` holds the spot (`WindowPlace` and the opened agent), back and forward (`WindowTrail`, 50 steps, an agent that has left
is skipped), the column's per-place choice (`chief_column_flips`; an older `fleet_rail_hidden` answers for the Dashboard only while the key is absent),
`sidebar_width` and `sidebar_folded`, all in `panel-position.json`. `PanelView`'s old flags are computed from it. The sidebar lists Dashboard, Board, Agents,
Terminals, Library, the projects, the five agents, then Autopilot and History. The window opens on the Dashboard at launch and whenever something waits, else
where it was (`WindowOpening`).

**One coral count.** `NeedsYou` is the only caller of `Inbox.items`, and its `count` is the daemon's number (`docs/session-state-contract.md`, *The need-you
number*), the list's length only on an older daemon; a staff entry opens its own conversation; the toolbar label and its list, the Dashboard's sidebar badge,
the project rows and the Dashboard's cell all read it. Lead, Support and Chief rows show a hand, never a number.

**One key table.** `WindowCommands` names every window key, its menu and its analytics word: ⌘1 to ⌘7 the seven views (Agents is ⌘7: it came last and moved no
key), ⌃1 to ⌃9 the projects, ⌘[ ⌘] back and forward, ⌘J the next waiting, ⇧⌘N the list, ⌘K and ⌘F, ⌥⌘0 the column, ⌃⌘S the sidebar, ⌘/ the shortcut sheet, and,
only while a message field has the caret, ⌥⌘E larger or smaller and ⇧⌘A a file, and, only while a chat is scrolled up, ⌘↓ its newest message
(`docs/comm-composer.md`). The key monitor, the File, View and Go menus (`WindowMenus`), the sheet and the finder read it. A hosted terminal lets every ⌘ chord
through except the line-editing keys, copy, paste and select all; ⌃ digits stay the terminal's. So **⌘K no longer clears a terminal**. Escape climbs one ladder,
`RailLayout.escapeRung`: end typing, close the list under the coral label (the palette steers its own Escape, and a popover of the window closes itself), close
the floating column, close the open agent, leave a drill, then go Back. It never puts the window away. **One press delivers one intent**
(`KeyRouter.escapeText`): with a caret it ends typing, the next press clears the search on show (the Library's, or the Board's on the Board).
`RailLayout.pane(for:)` turns the spot into the pane `ChiefPlacement` and the usage rules read.

**An agent beside the Board.** On the Board, where the wide pane keeps 420 points for the board and 480 for the agent, the two stand side by side with a
draggable divider (`BoardBeside`, width `agent_pane_width`; a double press returns 480); everywhere else the agent covers the content. The pane's views are one
stack in both cases, so the terminal is mounted once and the board is never unmounted or disabled; while covered it claims no keys.

**Closing, asking and leaving.** Closing an agent takes its spot off both stacks (`WindowTrail.close`), and Escape's last rung on the Dashboard or the Board
with nowhere behind does nothing. The opening rule stands aside when a banner, a card, the talk bubble or a menu moved the window while it was away
(`WindowNav.noteAway` / `openOnShow`). Back onto an agent's place chooses that agent's tab, and skips a place whose conversation has closed
(`WindowNav.isOpen`). One that closes while it is on show, or a Lead's that Back returns to, says **This conversation has closed.** with a button to open it or
the main Lead, and draws no composer (`PanelView.conversationClosed`): never another agent's conversation. A refused Chief or Support open is said under the
row, or as a banner while the sidebar is folded. A picked agent chooses its place before the move (`PanelView.placeForAgent`): from a page it opens on the
Board, from a terminal place on Terminals when its terminal is hosted, else on the Board; `routeTerminals` only aims, since it also runs as Back arrives.
Widening past 1100 closes the floating column. Find anything takes the caret from a hosted terminal and gives it back on a plain close. A sheet on the window
greys the menus. Full screen puts the empty `NSToolbar` away. A quit sends the held press first, for at most 0.7 seconds (`LastSends`, inside `PanelExit`'s
one-second backstop). Before the first picture the label says *Connecting…*, never *All clear* or *live*.

**Widths that give way.** A docked column is drawn no wider than leaves the toolbar 508 points (never under 260, `WindowLayout.dockedColumn`), the toolbar's
title is cut last, its search field keeps 170 points and one limit ring stays. The shortcut sheet's groups scroll.

**An old picture never looks live.** `DaemonClient.link` (`WindowLinkRule`: 12 seconds unheard and 2 since the window asked) dims the content and the column's
head and turns the label into *As of 14:02*; nothing is disabled. Before the first picture the content says it is connecting. The line under the toolbar's title
(`WindowToolbar.detail`) says what is shown: *All projects · live*, one name, two names joined by *and*, else the number, with *· as of 14:02* while silent. A
`DaemonClient` nobody started (a test's frame drawn off screen) asks port 0, never the running Dark Army.

**Costs** (`WindowPlace.costs`, `RailLayout.LeftPane.costs`, `CostsPage`) is
reached only from the Dashboard's Spend today: it has no number, sidebar or
More row, covers the board, and Back or Escape returns. It reads
`GET /api/costs` on opening, on a change of range and every minute while the
window is visible.

## The panel is an ordinary window

`.regular` activation policy, a titled/closable/miniaturizable/resizable `NSWindow` (`.fullSizeContentView`, hidden title: the toolbar row sits under it) at
`.normal` level with `.moveToActiveSpace`, in Cmd-Tab and Lead Agents, with a real menu bar and Dock icon. The red close button and ⌘W put the window away
exactly as the strip's toggle does (`windowWillClose` mirrors `hide()`; `isReleasedWhenClosed = false` keeps the object for the next `show`). App-menu Quit
routes through `PanelExit.requested`; a Dock-tile quit with a sheet up is refused by AppKit, accepted as residual. A Dock-icon click only ever shows the window;
⌘H, the red button and the strip hide it.

**One Dock icon, whichever build.** The panel's nested `Dark Army.app` is the Dock app, so the menu bar starts it hidden at launch (`_warm_panel_for_dock`) and
a pinned icon lights up rather than a second tile appearing on the first strip click. A pinned icon clicked with no panel running launches a lone panel (parent
launchd, stdin not driven, no `--hidden`): `DockLaunch` hands the click to the app around it — the `com.bob-companion.panel.dock-open` distributed notification
for a running menu bar, `--show-panel` for one it opens — and exits before claiming `panel.pid`. `build.sh --install` syncs the bundle in place (`rsync
--delete`, verified, else delete-and-copy) so the pinned bundle keeps its identity across builds. `windowDidChangeOcclusionState` writes the platform's
visibility into the same `visible`/`boardOpen` gate the stdin fast path writes; stdin stays primary, both writers idempotent through `didSet`. The occluded edge
closes the gate after `OcclusionGrace.seconds` (4 s), cancelled by any seen edge, the fire recomputing the union; hide, close and quit stay immediate.
Appearance stays `.darkAqua`.

**The Dock icon carries the Needs you number** (`DockBadge.swift`, the only writer of `NSApp.dockTile.badgeLabel`): the strip's own figure, the one need-you
number, never `snapshot` (which freezes while `hide()` has stopped the SSE client). The menu bar sends it over stdin as `badge` from `on_needs_you_change`'s
`callAfter` hop (`PanelProcess.set_badge`: `alive()` + `_enqueue`, never `_send`, so a dead panel is skipped, not respawned) and as `dock_badge` on every
context push, so it stays current with the window closed; blank at zero, `99+` above 99.

**A right-click on it lists what waits** (`DockMenuRules`, `applicationDockMenu`): the first eight entries of `NeedsYou.waiting(in: client.newest)` with their
time, each opening its own entry through `NeedsYouDoor`, then Show all, Show Dark Army and Next Waiting. It is built from memory at once: hidden, the panel
reads the state once when the badge moves and once after the menu was opened (`DaemonClient.readOnce`), with no timer and no second stream. Before the first
picture it claims nothing.

## A frame per screen

`Placement.swift` holds **a frame per screen** and the board's tick/fold sets: `frames`, keyed by `CGDirectDisplayID` holding `[x, y, w, h]`, written with the
read-merge-write discipline of `board_projects` / `board_folded_lanes`. `applyStoredFrame` resolves the screen (anchor hint → the window's own screen → main),
takes the stored frame or a centred 0.8-of-visible default, and **clamps on every show**. Saves ride a 0.5s coalescing timer off
`windowDidMove`/`windowDidEndLiveResize`, never `setFrameAutosaveName`. The anchor the menu bar sends on `show` picks the *screen*, nothing more.

## Settings is a window with a sidebar, built from one descriptor tree

In full: `docs/settings-window.md`.

## The keyboard is one reader, and the verbs are one object

↑/↓ select, Enter jumps, Space unfolds the selected agent's last message in the pane (`toggleFullText`), D dismisses, S stops, R deletes, W closes the terminal,
the window's chords (*The window's frame*), ⌃Tab / ⌃⇧Tab walk the seven views, and Escape climbs `RailLayout.escapeRung` (*The window's frame* states the
ladder).

**The letters are one table, read twice** (25 Sep 2026, `plans/2026-09-25-usability-accessibility-pass.md`). `TriageKeys.table` (`TriageKeys.swift`, Foundation
only) maps each character to its `TriageIntent` and its word; the monitor performs `TriageKeys.intent(for:)` and hands anything the table does not name back to
AppKit, and the **?** button in the brand bar (or the `?` key) opens the shortcut sheet, composed from the same table — a view, never a tooltip (*The palette,
the sheet and the rail*, below). The words are `Verbs.swift`'s, the list the phone shares. **A plain Tab is AppKit's**: it walks the keyboard focus between the
drawn buttons (Full Keyboard Access) and is never consumed; the page walk is ⌃Tab, handled only while no text box holds the caret. Stop and Delete are also
drawn — `StopBar` where `canStop`, `DeleteBar` on an abandoned row, in the page's last box (`AgentVerbBars`) over the same `RowActions` gate — so the arm the
letters set is visible. **A focused control takes Return and Space**: the Tab-reachable controls claim their focus in `FocusedControls` (`KeyboardFocus.swift`),
and below the terminal and caret guards the monitor performs `TriageKeys.handsToControl`, handing the two keys to the control; with nothing focused they are
Jump and Unfold as before. **One cursor, never two**: an arrow (`TriageKeys.endsControlFocus`) clears every claim and takes the focus off before it moves the
selection, and a selection change clears the claims too. `ClaimsKeyboardFocus` is the one writer — it withdraws on disappear, and under
`keyboardClaimsSuppressed` (the board covered by an agent's detail) its control leaves the focus chain and claims nothing, so a verb nobody can see is never
pressed. An inbox entry and a card tile open on Return (a tile on Space too) only while the view itself is focused — on this platform Return presses the default
button, never a focused one, and a child's Return never bubbles into its parent. Pinned by `test_panel_keyboard_reach.py`.

**One agent, four tabs** (27 Dec 2026, the redesign's step 6b). An agent's page (`AgentDetailPane`) has **Summary, Card, Chat and Terminal**, each only where it
applies: Card where the session is on a board card, Chat where `DetailTab.readable` (hosted, or a harness whose journal the daemon opens), Terminal where Dark
Army hosts it. One tab draws no control, and a remembered tab that is no longer offered draws Summary. `DetailTab` is the Mac's own (the phone's page has two
buttons and keeps its own enum); `TerminalWhereabouts` beside it stays byte-equal.

- **The bar** is `AgentPaneBar`'s words in one of two places: the window's toolbar (`PlaceBar`, filled by `PanelView.agentBar`) when the page is the agent's
  own, or `AgentPaneRow` on top of the page beside the Board and on the Terminals page. Under `AgentPaneBar.toolbarFits`, or with the sidebar folded, the
  toolbar keeps the name and the tabs move to the row; the toolbar measures once and tells the page (`DetailMemory.tabsInToolbar`). The title is the card's,
  else the agent's name; then name, project, where an unhosted terminal is, the state with its wait counted, and the time left only where the board has an
  estimate.
- **One question view.** `AgentAskView` draws the ask of `AskModel.ask(session:)` on Summary (first, coral), in the chat above the message field and as a strip
  over the terminal; Card says the ask is there and leads to it. It keeps no answer: every press is `AskPresses`', with its five seconds of Undo. A question in
  several parts is one part at a time, read back, then one Send. Where Dark Army cannot type, every option is read only with the way to the terminal; the reply
  stays there when the channel reaches the agent. A question already there when the page opens is given the keyboard unless somebody types; a permission never
  is. While it holds it, `KeyRouter.askHeld` hands the ask its own keys (digits, Return) first.
- **Summary** is two columns from 900 pt, one `AnyLayout` so a written reply survives a resize: the question, the reply, *What … said last* with its report and
  reviews, and the last five steps (read from the journal on open and when the tool or state changes, no timer); then Progress, This session and Works with.
  **Card** holds the card, its road, six figures with *All figures*, the collaboration map and how the work got here.
- **One box of verbs.** `AgentVerbBars` holds Stop, Delete, Rebuild, Low priority, Local model, close, Hide, Open in terminal and Dismiss: last on Summary, in
  the chat (Stop only once armed, the message field stops a turn), and on Card and Terminal only what is armed. A refusal (`AgentRefusal`) stands under the bar
  on every tab until it is put away.
- **Chat reads the journal and never attaches the terminal.** Drawing `TerminalPane` *is* the stream and the Mac's claim on the pty's width, so only the
  Terminal tab does it.

**The page remembers its tab.** `DetailMemory`: keyed by session id, held in the panel process only — never a preference, a file or a snapshot key — and pruned
when the snapshot stops listing the session. `PanelView` keeps one, for the agents' pages; the Terminals view draws terminals, not pages. It is not observed by
the window (`DetailWatch` wraps the toolbar alone), and every write assigns only on a change. The place is derived from the session id on every pass, never
copied into `@State`, so no frame draws one row on another's tab. A Jump still wins (`AgentDetailPane.landing`).

The keys are **⌥⌘1** Summary, **⌥⌘2** Card, **⌥⌘3** Chat and **⌥⌘4** Terminal, `TriageKeys.detailChords`, matched by **key code** (18 to 21) with ⌘ and ⌥ down
and ⌃ and ⇧ up — a layout with Shifted digits still works. Not ⌘ digits (the views), not ⌃ digits, which reach a pty as control bytes, nor ⌥ digits, which
compose. ⌥⌘ together types nothing, so the rung sits below the switcher guard and above Escape and the caret guards, gated on `KeyRouter.detailTabsShown` (the
tabs on offer), and works with the caret in a field; inside the terminal branch it is the fifth verdict, `.triage`. The tabs' hover text and the shortcut sheet
are drawn from the same list. An outside push-to-talk shortcut set to ⌥⌘ and a digit would fire here too.

**The palette, the sheet and the rail** (6 Dec 2026, UI audit B4, `plans/2026-12-06-ui-audit-pass.md`; pinned by `host/tests/test_mac_keyboard_and_layout.py`).

- **⌘K is Find anything and ⌥⌘0 the Chief Agent column**, rows of `WindowCommands.table` like every window key; ⌘J is Next waiting. The monitor's rung sits
  below the hosted-terminal branch and above the switcher, Escape and caret guards. A hosted terminal lets both through (*The window's frame*).
- **The palette owns no verb** (`CommandPalette.swift`, Foundation only; `CommandPaletteView`). It lists doors onto verbs the panel already performs, each with
  the key that does the same: the selected agent's letter verbs, Jump and the ⌥⌘1 to ⌥⌘4 tabs (from `TriageKeys`, listed only while an agent is selected, so
  Stop and Delete still arm first); the seven views (⌘1…⌘7), the waiting list and the five agent places; the Map, the column, the sidebar and the sheet; the
  projects (⌃1…⌃9, All, More projects… ⇧⌘O); every agent row; the Lead Agents, the Chief Agent, the Delivery Agent, Support Agents and the Scout Agent by name,
  each opening its own conversation (`Action.conversation`); every card (opened in the card window, `openEditor`); and Settings and its nine sections (the
  `.panelOpenSettings` post carries the section). Every word of the query must match; a title starting with the query sorts first. The monitor's palette rung,
  **above** the sheet guard, takes ↑ / ↓ (wrapping), Return and Escape (`CommandPalette.key`); every other key types. It floats over the frame rather than being
  a sheet. Before anything is typed it lists the seven views and what was lately chosen (memory only); an empty result names the words typed.
- **The shortcut sheet** (`ShortcutSheet`) replaced the one-line legend under the bar: `TriageLegend.groups` — **Places, Projects, Agents, Going, Window, On the
  selected agent** — every key a keycap chip (`KeyCaps`) beside its word at 12pt, each table key named exactly once; Done or Escape closes it.
  `TriageLegend.line` stays as the flattened text for VoiceOver and tests.
- **The Chief Agent column is dragged between 300 and 560pt** (`FleetRailLayout`, `FleetRailDivider`): the hairline has a 7pt grab with the left-right resize
  cursor, the width moves live and is saved once on release, a double click puts back the standard 340. A width stored up to the old 640 is drawn at 560. The
  width is kept in `panel-position.json` under the key `fleet_rail_width` and the hidden state under `fleet_rail_hidden`, merge writes beside the frames and
  folds: an absent, malformed or out-of-bounds width reads as 340, an absent or non-boolean hidden flag as shown, the defaults remove their keys, and an older
  build ignores both. The map sizes off the drawn width (`EnvironmentValues.fleetRailWidth`). The window's floor still assumes the standard rail; a wider rail
  takes its room from the board.
- **A bar button and ⌥⌘0 hide the rail** — the brand bar's `sidebar.right` button beside **?**, its hover naming the chord (`FleetRailLayout.tooltip`), lit
  while the rail is drawn and dim while it is hidden; hidden, the wide pane takes the room, and `/` (the rail's filter) brings it back.

A local `NSEvent` monitor (`installKeyMonitor`, `KeyMonitor.swift` — an extension of `AppDelegate`, split out of `main.swift` on 20 Sep 2026 beside
`StdinCommands.swift`), not `onKeyPress`; it asks the view (`KeyRouter.editing`, published up from `@FocusState`), never `panel.firstResponder`.
Arm-then-confirm lives in `RowActions`, not the row, and moving the selection disarms it. A **confirmed** Stop or Delete enters `RowActions.stopping`, which
fades the row until the *snapshot* stops listing it as live (never on the HTTP 200). The filter appears only above eight rows and **overrides a collapsed
section**.

### A focused hosted terminal owns every key

The monitor's terminal branch sits below the sheet, card-window, Library-window, pairing-window and settings-window guards and **above every triage rung**,
gated on `keys.terminalFocused` *or* `TerminalFocus.holdsCaret(window)` — the published flag rides a 0.15s poll and cannot be the only test, so AppKit's own
answer at the instant of the press is the floor underneath it.

**A focused assistant switcher owns its keys too.** The card face's `ProviderSwitch` is one focusable group (a roving cursor, ← / → to move it, Space or Return
to choose, Escape to let go, Tab to leave) and it handles those keys itself through `onKeyPress`. The monitor's guard is `KeyRouter.controlFocused` — folded by
`PanelView` from `BoardState.switcherFocused`, **the id of the card whose switcher holds the keyboard** (`nil` for none), `searchFocused`'s route with an
identity in place of a bool — and it sits **below** the terminal guard and **above** Escape and the letter verbs, returning the event untouched. It is
deliberately not `keys.editing`: Escape on `editing` ends typing and the next press empties the search, and a focused switcher must not. Every card face reports
through `noteSwitcherFocus(card:focused:)`: a claim always lands, a release lands only from the card holding the slot — a snapshot that rebinds or recycles
*another* card's tile fires that tile's disappearance, and a bool would have been cleared while the focused row still drew its ring. The slot is **assigned only
when its holder changes**: the lazy rows tear tiles down on every scroll step, and an unguarded `nil = nil` republished `BoardState` — every tile, row and the
panel — once per tile scrolled away, the board's scroll stutter (`BoardScrollRedrawTests`). The slot is released on the switcher's own Escape, on its
disappearance, and on every hide of the panel — where `AppDelegate.releaseSwitcherFocus` resigns the first responder (guarded on the slot being held, so the
hosted terminal's caret and a dictation-promoted field are never the responder it resigns) and the row's own `onChange` clears it; `PanelView`'s by-hand clears
are the floor, never the only release. The card window and the ad-hoc sheet need no guard: the window and sheet guards above already return every key. The rule
deciding the tiles, the group's spoken value and where the cursor may move is `ProviderChoice`, byte-equal on the phone.

Inside the branch nothing is decided: `TerminalKeys.verdict(keyCode:flags: characters:)` is one pure table — no AppKit event in its signature, so every row is a
test case without a window (`panel/Tests/BobPanelTests/TerminalKeyTests.swift`) — and the monitor only performs it. Five verdicts: **`.type`** bytes handed to
the view's own delegate (`TerminalFocus.send`, the route every other keystroke takes), **`.app`** a SwiftTerm method called directly, **`.swiftTerm`** the event
returned to AppKit, **`.nobody`** consumed and dropped, **`.triage`** an intent sent to the view (`KeyRouter.send`).

| Combination | Verdict | Why |
|---|---|---|
| ⌘⌫ / ⌘⌦ / ⌘← / ⌘→ | `.type` `^U` / `^K` / `^A` / `^E` | a ⌘ key becomes an editing selector and `doCommand` drops the ones it has no case for in silence |
| fn-⌫ (unmodified) | `.type` `ESC [ 3 ~` | lands on `deleteForward:`, same silence |
| ⇧⏎ / ⌥⏎ | `.type` `ESC CR` | a new line, not a send — see below |
| ⌥⌫ / ⌥⌦ / ⌥← / ⌥→ | `.type` `ESC DEL` / `ESC d` / `ESC b` / `ESC f` | the four things Option gave as Meta, restored by name |
| ⌘K | `.type` `^L` | the clear a shell performs itself, so the daemon's emulator sees it and it survives a reattach |
| ⌘C / ⌘V / ⌘A | `.app(.copy/.paste/.selectAll)` | SwiftTerm's own. `copy` is called **only where `selection.active`** — the Edit menu's `validateUserInterfaceItem` gates it there and calling the method straight bypasses that, and SwiftTerm's `copy(_:)` is unconditional: with no selection it clears the pasteboard and writes an empty string. With no selection this does nothing, exactly as VS Code |
| ⌥⌘1 to ⌥⌘4 (key codes 18 to 21) | `.triage(.showSummary)`, `.showCard`, `.showChat`, `.showTerminal` | the tabs of an agent's page; they type nothing at the pty, and are consumed even where no tabs are shown (Lead Agents' column) so they never reach `doCommand` |
| ⌘⌥O, ⌘⌥← / ⌘⌥→, ⌘X / ⌘Z / ⌘⇧Z / ⌘↑ / ⌘↓ | `.nobody` | ⌘⌥O is SwiftTerm's hidden `optionAsMetaKey` toggle and must never fire by accident; the rest reach `doCommand`'s unhandled-selector print |
| ⌘W / ⌘M / ⌘H / ⌘Q / ⌘, | `.swiftTerm` | the window's and the app's; ⌘W asks about a tab that can be closed (*The tab row*), else hides the panel, and the pty belongs to the broker |
| everything else — Escape, Tab, Return, Space, the arrows, every letter, every ⌃ and every ⇧ combination | `.swiftTerm` | SwiftTerm's handling is correct for all of them, and ⇧ is what selects text while an application tracks the mouse (`shiftBypassesMouseReporting`) |

Ordering inside the function is load-bearing: ⇧⏎ / ⌥⏎ first (Shift alone would otherwise fall into the unmodified rung), then the ⌥ rows **before** the bare-key
fall-through, then the ⌘ rows, which require `.command` present and `.control` absent — so ⌘⌃← is SwiftTerm's and not ⌘←'s.

**ESC CR rather than the kitty keyboard protocol.** Return is not a kitty functional key, so `keyDown` falls through to `interpretKeyEvents` → `insertNewline:`
and the modifier set is empty by the time any encoder sees it. Negotiating the protocol is not available either: `vtgrid._csi` drops every private-marked CSI
whose mark is not `?`, so `CSI = flags u` and `CSI > flags u` are never recorded, `Screen.paint()` replays DEC private modes alone, and **nothing on Dark Army's
pty answers a device query at all** — `vtgrid` is pure and performs no I/O — so an assistant's startup `CSI ? u` goes unanswered and `keyboardEnhancementFlags`
is empty on both sides for the life of the session. ESC CR is the sequence the assistants already accept.

**Option composes; it is not Meta.** `TerminalLook.apply(to:)` sets `optionAsMetaKey = false` (SwiftTerm defaults it true) and is re-asserted from
`Coordinator.attach(session:)`, matching Terminal.app and VS Code's `terminal.integrated.macOptionIsMeta` default, so a Polish or German layout types its own
characters. There is deliberately **no preference and no settings row** for it (the cyber cursor's switch, below, is the pane's one preference):
`SettingsMenuModel.rows` is the settings window's only inventory and a key can never be renamed.

**The hosted terminal wears the cyber cursor.** A port of the MIT ghostty-cursor-fx "cyber" effect (credited in `CyberCursor.swift` and
`THIRD_PARTY_NOTICES.md`). `CyberCursorOverlay` is a transparent `NSView` above `PaneTerminalView`: `hitTest` nil, rect-scoped invalidation only. It paints the
green block, a decrypt over a typed letter's cell and two episodes, **Enter** (rain through the input box, found on the character grid once per episode;
`CyberGeometry` replicates SwiftTerm's internal cell maths) and **done** (two sweeps that meet). **Triggers:** the local Enter (`noteInput`, the whole frame
before a paste is chunked; CR, never ESC CR) and the snapshot's bucket hop (`Agents.row(session:)`: into `running` is Enter, out of it to `waiting`/`sleeping`
is done); a local Enter mutes the hop for 3 s. **`CyberScheduler`:** 1/60 s in an episode, 1/15 s within 30 s of activity, no timer when hidden or covered
(`GraceCover`), scrolled back (normal buffer; the alternate screen reports 0), quiet or under Reduce Motion, which leaves a still block. Hidden output never
wakes it. **Switch:** `cyber_cursor` (on, never renamed, panel-only, off `PHONE_PREFERENCES`), one row under General, **Hosted terminal**; off restores the pale
caret via `TerminalLook.applyCaret`, apart from `apply(to:)` so its pins hold.

**Classic look.** Chrome is Liquid Glass on macOS 26 (`Glass.swift`: one helper, smoked glass, never glass on glass); `classic_look` (off, never renamed,
panel-only, off `PHONE_PREFERENCES` and the proposable settings), one row under General, draws every glass call as the opaque Signal look it was, as do Reduce
Transparency and macOS 14. Every window's root sets `signalGlassAllowed` through `.signalLook(client)`.

**A click claims the caret.** AppKit does not promote a plain `NSView` on click and SwiftTerm's `mouseDown` never asks, so once the caret left the pane nothing
brought it back. `PaneTerminalView` overrides `mouseDown` — calling `makeFirstResponder` **before** `super`, because a click inside an application tracking the
mouse is forwarded as a report and returns early — and `viewDidMoveToWindow`, plus a `NSWindow.didBecomeKeyNotification` observer in
`Coordinator.startFocusWatch()` torn down in `shutdown()`. All three ask `TerminalKeys.claimsCaret(paneAttached:windowIsKey:currentIsTerminal:
currentIsEditable:askHolds:)`, whose last two clauses stop this becoming a theft in the other direction: a reply field, the board's search box or the question
over the pane keeps a caret a person put there. `keyDown` is `public` and not `open`, so it is **not** overridden; the monitor is the seam.

**And dictation may not take it.** `DictationFocus.promote` refuses (`mayPromote(currentIsTerminal:currentIsEditable:)`) while a terminal holds the caret, and
its `.flagsChanged` monitor promotes only for the *recorded* push-to-talk modifier (`isShortcutModifier`), never for every modifier down. The old behaviour was
the whole fault: `firstEditableTextView` skips only `isHiddenOrHasHiddenAncestor` and the board under the detail sits at **opacity 0**, so pressing Shift to
type a capital letter moved the caret into the board's search field and every letter after it was read as a triage verb. Where the talk key's press took the
keyboard from marked words and the next key is ⌘C (Option allowed), `DictationFocus.giveBack`, first in the key monitor, hands it back so the copy reaches them;
the loan ends on release, on losing the app or window, and on a mouse press. A hold to talk is unchanged.

**`.app` and `.nobody` both need a terminal that is really there.** The branch is entered on the poll *or* `holdsCaret`, so for up to 150 ms after the caret
leaves the pane the flag is still true; all three arms hand the event back when `TerminalFocus.terminal(in:)` is nil, so ⌘X / ⌘Z are not taken away from the
field that now has the caret.

**The OSC-52 clipboard *read* is deliberately unanswered.** `Coordinator.clipboardRead` returns nil. SwiftTerm's `oscClipboard` answers a bare `ESC ] 52 ; c ;
?` by base64-ing the delegate's answer back **up the pty, onto the input line**, and the trigger is output the pty printed — a `cat` of an untrusted file, a
diff, a stray `printf` — not a gesture a person made. So answering would hand the whole system clipboard, passwords and tokens included, to whatever is running,
with no prompt and no log line. Terminal.app does not implement the read, VS Code does not, and iTerm2 requires opt-in, so answering is *more* permissive than
all three parity targets; the phone's identical delegate agrees. The **write** half (`clipboardCopy`) stays, and it is **not** free: it is reachable from pty
output by the same route, so an agent printing `ESC ] 52 ; c ; <base64>` replaces the person's clipboard silently. It is kept because it is the direction a
person still has to act on — the substituted text does nothing until they paste it — and because it is what this pane has always done; gating it behind a
preference is its own change, not this one. ⌘V never comes this way at all: `TerminalView.paste(_:)` reads `NSPasteboard.general` itself, on a keystroke.

**Paste is chunked, not refused.** `Coordinator.send` splits outgoing bytes with `TerminalKeys.chunks` at `frameLimit` (128 KiB) — under the daemon's
`TERMINAL_MAX_RAW_BYTES` (256 KiB), which refuses an over-long raw write whole. Order holds because `TerminalStreamConnection` serialises every write on its own
queue; it is still one socket and still no drain wait. Bracketed paste survives a reattach because `Screen.paint()` re-emits `\x1b[?2004h`.

**A dropped file types its path**, as in Terminal.app and VS Code's terminal, by **one rule on both routes**: a hosted terminal (`PaneTerminalView`: a session's
Terminal tab, a card's run, Lead Agents) and the Comm chat's input (`CyberNSTextView` and the dock around it, through `CommDrop`, which asks `TerminalDrop` for
every step). Each path is backslash-escaped outside `[A-Za-z0-9/._-+,:@%]` and non-ASCII letters (`TerminalDrop.escaped`), single-quoted whole when it holds a
control character, several joined by a space. **A file inside the session's own folder is named relative to it** (`TerminalDrop.named`, against the agent row's
`cwd`, decoded verbatim and `""` when absent): `src/a.swift`, with `./` before a name starting with `-` or `+`. Everything else keeps its full path: no folder
known, the folder itself, a sibling sharing only the start of its name, a file anywhere else (a card run's folder is its worktree, so the main checkout's copy
is *outside* it) and **a picture** (`png`, `jpg`, `jpeg`, `gif`, `webp`), so a Claude session attaches it. The terminal types one trailing space; dropped text
that is not a file is typed as it is. Picture data with no file behind it (out of a browser or a preview window) is written as a PNG among the drop copies below
(`TerminalDrop.stageImage`) — on the drop, never the hover — and typed by its full path. The bytes are wrapped in bracketed-paste markers when the program
turned bracketed paste on — how Claude Code recognises a dragged image path — and go through the pane's own `send`, so chunking, the reconnect note and the
exited guard all apply. **A drop never presses Enter**: `TerminalDrop.bytes` returns `nil`, and nothing is typed, when the text holds an `ESC` (it could close
the fence early) or, while the program reads unfenced keys, any control character but tab (a line break is Enter; the daemon's `TERMINAL_CONTROL_REFUSAL` rule)
— so multi-line text dropped on such a program types nothing at all. A dropped regular file inside a folder macOS guards per app (Desktop, Documents, Downloads,
Pictures, Movies, Music, iCloud Drive) is typed as a **copy**: the assistant runs under Dark Army's terminal host, which holds no grant to those folders, so the
original path reaches it as "Operation not permitted". On the drop (never the hover) the panel, which may read what the person dropped on it, copies the file to
`dark-army-drops/<uuid>/` (`0o700`) in its own temporary folder and types that path, which keeps its full path; a file in a git work tree under such a folder is
not copied, so its edits land in the real file. A folder, a file over 25 MiB (`TerminalDrop.stageMaxBytes`) or a failed copy types the original path; copies
older than a day are swept on the next drop. **The chat differs in one thing, for the phone**: a picture is copied into Dark Army's attachments folder instead
(`CommDrop.pictureExtensions`, the image kinds cards may carry), which the phone's thumbnails are served from; every other file is named in place, never copied
there. Over the field a drop lands at the drop point; anywhere else on the dock it lands at the caret the field last had (`CommDrop.inserting`, the end when it
has had none), a space either side where a word would touch it (`CommDrop.spaced`). The chat's drop only edits the draft; only the person's Send leaves the
panel. **The card window's file rows drag as files**: its attachments and its Referenced files offer the file's URL (`PanelFileDrag.provider`; an empty provider
for an empty or missing path), so they drop on a terminal or the chat exactly as from Finder. `TerminalDropTests`, `CommComposerSupportTests` and
`PanelFileDragTests` table it.

## Card verbs and one confirmation rule

The UI audit of 6 Dec 2026 (`plans/2026-12-06-ui-audit-pass.md`, B-cross), on the board tile, the card window and the phone alike.

- **A board card shows one button**, outlined, in `CardVerbWords`' words: the next step by `CardActionWeight`, or nothing while it cannot be pressed
  (`CardMainVerb`). The rest are **one list** (`BoardCardMenu`), behind a right-click and the three dots in every row. **Every gate is written once**
  (`CardOffers`); every board write leaves from `BoardCardActions`, and the daemon re-checks it. Start in a new tab is in the list, never primary.
- **No Done while a card is being worked on** (22 Dec 2026). The daemon publishes `being_worked` on every In progress card: the link is `dispatching`; or `live`
  and the session's turn is still open (registered, thinking, working, waiting, a failed tool, the running bucket, an open question or prompt, a usage limit it
  will continue); or it went quiet mid-turn; or it is a running goal whose pilot is heard. Before the first agents snapshot it answers `run_active`. While it is
  true `CardActionWeight` outlines nothing there (Answer still leads a waiting decision): the tile, the line and the card window draw no button and Mark as done
  is in the list. Once it is false Done is primary again, with the status line "The assistant has stopped — not marked done yet". An absent field (an older Mac)
  never hides Done and never adds one.
- **A card waiting on a decision outlines Answer** (13 Dec 2026): in any column but Done with `decision_due` (Backlog and Prep since 13 Dec 2026, scouts
  included; Delete on a no-work Prep card still leads), `CardActionWeight` (`answerOffered`) outlines Answer. Pressed on the tile or line it opens the card
  window; there it shows Summary with the question's field ready to type, and writes nothing. While the page holds the question, its own Answer is the filled
  button and the row's is outlined (`CardToolbarRule.filled`).
- **One rule for confirming** (`CardVerbWords.confirm`): a press is **held** five seconds with Undo (`LookPresses`, one at a time, the card read again when the
  wait ends; another next step, a move or a remove drops the card's held press unsent), **asked about** in one pop-up (`BoardState.cardAsk`: unplanned or
  changed plan, done while a session works, merge nobody reviewed, remove), or **sent** at once (Run review, Take out, Move up and down). Moves to Prep or
  Backlog and a starting drop are held. The question is drawn at the tile, or the board's top edge where no tile shows it; while it is up the key monitor hands
  it every key; Return acts once, Escape nothing. A refusal stays under the card, with Try again where `RefusalRecovery` offers it (never for a move), and ✕.
  **The card window is the same**: `BoardCardActions` sends for both, its question is `BoardState.windowAsk` (`cardAsk` stays the board's), and the toast with
  Undo stands in the window in front. Clear finished cards asks once against the exact set. Off the card, Stop, Delete and Close terminal arm in place as
  `[Verb] [Cancel]`, Cancel on the arming spot (`RowBars.swift`); keys press twice. The phone's Inbox Dismiss fires at once with a 5-second Undo
  (`NeedsYouView`). Every button verb is sentence case; in-flight marks stay caps.
- **Column headings** (B6) hold `+` on Prep and a `⋯`, each entry only where it can act; the caption (`BoardColumn.caption`) shows only while the column is
  empty (`test_phone_theme_drift.py`).
- **The card window's row** (`CardToolbarRule`, `CardWindowView`): the title and its column, the three tabs, then one place that is the first of these to hold:
  Cancel and Save while editing; the held verb, dim, with Undo in the toast; Approve on the Plan page while the plan waits for it; the tile's own main verb
  (`CardMainVerb`); a line for a place in the queue; a ring and words while something runs; plain words for a finished card. Then Chat and Terminal, Messages
  and `⋯` (`BoardCardMenu` plus Edit, without what already stands in the window). In a narrow window the title gives way first, then the words shorten, then
  Chat and Terminal become icons with tooltips (`CardRowFit`); tabs and verb are never cut. A refusal stands under the row, with Try again where offered, until
  that verb is pressed again or it is put away. Keys: ⌘⏎ the row's verb, ⌘E Edit, ⌘S Save, ⌥⏎ Terminal, ⌘⌫ Remove, Escape one thing at a time (question, Edit,
  window). Edit's Cancel puts the card's words back at once and Undo brings the typed ones again.
- **Chat and Terminal** (`CardSessionDoors`): in the row on every page but Edit, and beside the agent's name in Summary's state block. Both open one agent: the
  first of the card's sessions with a reachable terminal (in Done the reviewer, then the merge's helper; the planner while it plans; else the card's own), or
  else the first still listed, with the first button alone. That one reads Open agent where the agent has no terminal of Dark Army's own, because its page has no
  chat (`firstTitle`). The card's window stays; the main window comes in front of it on that agent (`userInfo["front"]`), on the tab the press named (`CardSessionDoors.tab`; over the Terminals view a
  chat opens the agent's page beside the Board, `PanelView.placeForAgent`), or its
  editor's terminal does. A session that ended or is not listed is said in words there; a card no agent worked on shows neither.

## A window for each card

`CardWindows` holds a window and a `CardSheetFeed` for each id in `BoardState.openCards`; `BoardState` holds the models and says when a window is made, fronted
or closed (`cardFronted`, `cardClosed`). The same card is one window. The new-card form keeps its own (`CardWindowController`, `BoardState.editing`), and
neither closes or blocks the other.

- **Size and place** (`CardWindowPlace`): 1080 x 760, floor 700 x 560, times the panel scale; the next opens at the last one's size, 28 points right of and
  below it, inside the screen.
- **Closing asks nothing.** A model that `holdsUnsent` (a message, an answer, a note, a changed box) stays in memory by card id for the next open; nothing goes
  to disk. A card that left the board says "This card is gone" and its words go with it. A form nobody typed in follows the card.
- **Both ways the main window is put away** flush the held press, then close every card window. `seenNow()` counts any that is visible. `KeyMonitor` hands keys
  back for each, its pop-ups (`parent`) and its sheets.
- **A window redraws for its own card only** (`CardSheetFeed.card`, `facts`), and a covered or miniaturised one takes nothing in until it is seen.
- **The messages** (`CardConversation`, `CardMessagesRule`) are a column at the right from 1000 points of window width, 320 wide, dragged from 280 to 480
  (`cardMessagesWidth`), folded by its button or a double click on its edge; narrower, they lie over the page when asked for. A green dot on the button is a
  message that was not on screen. The list follows only a reader at its end. A line break is sent as a space; the field is emptied only by a confirmed send, and
  a refusal stands under it.
- **Escape** closes one thing at a time: a question or pop-up, the messages over the page, the form, the window.
- **The form** sends one guarded `board_update`, `blocked_by` only where it changed. A save another change turned away keeps every word and offers "Save anyway"
  and "Show the change", both versions of each field that differs.

## A card's three pages

No `Theme` colour stands in the page files; a person's typed words live in `CardWindowModel`, never in a page.

- **Summary** (`CardSummaryTab`) asks first (`needs`): the question the card's session is stopped on (`CardSheetFeed.ask`, drawn by `AskCard`; a permission is
  answered on the agent), the parked question, then the check (`CardCheckBlock`, whose steps are ticked on the screen only and whose Failed needs words). While
  one stands there its button is the filled one.
- **The state** (`CardStatePanel`) is `CardStateRule`'s sentence, the tile's own, and nothing else writes one. Under it the daemon's lines, then `CardRoad`: the
  stops of `CardJourney.steps` and of each `runRails`, across from 760 points and down below that. A stop turned down says why. A goal has `GoalMissionBand` and
  its readiness instead.
- Then how it was closed, the report and its GitHub issue, *Is this what you wanted?* (`OutcomeEditor`; a bare Yes sends "Accepted on the Mac, without a note.",
  Not quite needs words), what is wanted, who works on it, details.
- **Work** (`CardWorkTab`) has three parts. *Changes* lists the branch where it can be read, else the run's record: a column 240 wide beside one open diff, a
  menu below 760. Tests stand first, and the first file opens by itself. The branch read does not say which files are new, so only the record tags them. A note
  on a line (`ChangeDiffNotesView`) is added by Return, put away by Escape, changed or removed until sent; Shift-Command-Return sends them all as one message. A
  Merge pressed there carries the tip that was read (`readTip`). *What ran* has the run, the record's own words and the session. *Timeline* has the moments.
  Reading, unreadable, cut short, not text and no changes are five sentences (`CardWorkWords`).
- **Plan** (`CardPlanTab`, `CardPlanBody`) is at most 720 wide. The approval (`PlanApprovalStatus`) is read against the digest of the text on screen. The part
  after `## Technical detail`, the choices, the instructions, the crew and the files are folds.

## Searching and picking cards

**The search is the toolbar's** (`BoardSearchField`). Filters, the project, one goal and the card a jump named are labels in it (`BoardSearchTokens`); the
toolbar's line counts what matches. A narrow window keeps the icon, which opens the same field. *Clear search* takes words, filters and goal, never the project.

**One table names the board's keys** (`BoardKeys`): the monitor, a card's list, File ▸ Card and the shortcut sheet read it. `BoardKeys.takes` is the one guard:
none act while a field, a terminal, a sheet, a question, a list or another window has the keyboard. ⌘C alone also stands aside for marked words in whatever has
the keyboard (`MarkedWords.held`), and with no chosen card it is left to Edit ▸ Copy. Nothing in a closed menu holds a key. A key goes through the
same code as the drag or the press it stands for, and repeats only to move. Escape goes field, quick look, search, choice, one per press.

**The choice** (`BoardPick`) is one ringed card and the picked ones: ⌘-click takes or lets go, ⇧-click takes a run in one column, *Select…* shows a column's
boxes. A new snapshot never moves it to a neighbour. The bar at the bottom (`BoardPickBar`) offers the one step the cards share (`RowSelection.shared`), counts
and sends only those on screen that can take it, and holds the press five seconds with Undo. ⌘↩ presses it, else the chosen card's own button. The quick look is
drawn over the board and takes no press.

## A card says one state

In `docs/context-panel.md`, the board's drawing. A line's title and state share the room through `BoardLineRoom` (`BoardCardView.swift`), a queued line's too:
the shorter is drawn whole and the other gets the rest, so nothing is cut beside empty room. Short states share a column (112pt; 48 in the Queue, where the
short one is "Ready"). In a narrow line the project's name goes first and its two letters stay, and the words after the red hand are whole or absent. Resting the
pointer on a title shows it whole, with both of those.

**The score is on every form** as a quiet "P 97": in the slot Jump and the three dots appear in, so it costs the words nothing and gives way under the pointer
or the keyboard; before the state in the Queue, which has no such slot. "" is not scored and draws nothing, "0" is a score, and VoiceOver hears "priority 97"
after the title.

## The user sizes the window; content scrolls inside it

`PanelMetrics` sizes drawn bands from constants; the old popover's `Layout` and `bodyHeight` window arithmetic are gone. No `GeometryReader` may size the window
from the window. The Chief column is 340 logical points by default and dragged between 300 and 560 (above); the board's columns share the remaining pane
(`BoardColumnsRule`, below); ordinary-width usability and native accessibility still require observation (see [R24
protocol](research/r24-desktop-usability-protocol.md)).

## One scale grows the whole window

`PanelScale` / `ScaleHostView` is the single seam: the AppKit host draws SwiftUI into a canvas `1 / factor` as many points across, so every `PanelMetrics`
constant, every `Theme.mono` size, every literal frame and every padding grows together. Neither `PanelMetrics` nor `Theme.mono` is edited; they stay in logical
points. The four named steps (100/125/150/175) are `PanelScale.steps`; the settings window's **Window size** row is one pick per step (ticked through
`PanelScale.resolved`), because the dial was otherwise unreachable — the key is never renamed and `set_panel_scale` still rides the stdin/stdout channel and no
daemon action table. The pairing window and the settings window are deliberately unscaled. The pairing window never closes by itself: `PairingRule` says how a
code ended. The Library's own window (`LibraryWindowController`) is scaled like the card window: one reused `NSWindow`, named after what it shows, closable /
resizable, `.normal`, `.darkAqua` asserted. `hide()` and `windowWillClose` `forceClose` it with card, settings and pairing. Occlusion ORs into `publishSeen()`.
The key monitor's guard for it sits beside the card-window guard (`owns()` narrow, `isKey` total, below the sheet test) and takes Escape alone: it leaves the
note being edited, else closes the window.

**Checks (⇧⌘K) and Flags (⇧⌘F) are one kind of window** (`LookScaledWindowController`): made by `LookWindowStyle`, scaled, one of each, opened where it was
left (`window_frames` in `panel-position.json`), clamped on every show, force-closed by both hide paths after the held press was flushed, ORed into
`publishSeen()`. `owns` and `isKey` count a question hanging off the window. While one has the keyboard it draws the held press (`LookPresses.toastHost`).
Escape clears the search, then closes. ⇧⌘K opens the checks of the one project chosen in the sidebar, else of all.

**Checks by hand** (`ManualChecksView`, words in `ChecksRules`): what is still open first; filters Open, Passed, Failed and All, a search, a project. A check
asked for by its path is shown whatever was narrowed, or the page says it is not there any more. The open one is answered in the card's own block
(`CardCheckBlock`; ⌘⏎ is Passed). An answer is held as `check:<path>:<status>` in `LookPresses.shared`, the other answer taking its place; when it goes, the
check is read again and one answered elsewhere sends nothing. "Recorded" is said only after the daemon's answer. Notes and ticks stay with their check until
it is recorded or Dark Army quits.

## One empty state, a bare prompt, a contrast swap

Since 6 Dec 2026 (`plans/2026-12-06-ui-audit-pass.md`, B-mac-1; pinned by `host/tests/test_mac_rail_bar_and_empty_states.py` and `test_inbox_drawing.py`):

- **One empty state.** Inbox (*All clear — nobody is waiting*, **Open board**), Agents (Overwatch's still and quote, *Nothing running*), Terminals and the
  board's empty (**+ New card**) and unavailable (**Open log**) states draw `LookEmptyPage` (a failed read `LookFailed`): an SF Symbol, a heading,
  one line, at most one verb; the board's words are `BlankslateCopy`.
- **A loading sentence wears a live mark** (`LoadingLine`): the house caret (`AgentChatterView(.caret)`), never a spinner — `ProgressView` stays at zero
  (`docs/agent-chatter.md`).
- **The inbox row** lights `raised` under the pointer, draws its press as one `.primary` verb named by kind (`InboxLayout.verb`: Answer for a question,
  permission ask or start request; Review for finished work or a review report; Check for a manual check; Open otherwise), and Dismiss as a quiet ×
  (`.help("Dismiss")`). **Dismiss all** is `.quiet`, `.danger` once armed. That row left with the Inbox page; the × and Dismiss all are now on the two lists of
  `NeedsYou` (below, *Needs you lists*).
- **The top bar's prompt is the path alone**, `~/board/<scope>` (`PromptLine(host: false)`, no `$`); the view switch's segments are 26pt at 12pt
  (`BrandBarRules.segmentHeight` / `segmentType`) and the settings press is 28×28 (`SettingsButton.hit`).
- **A rail tile** wears its badge in `onNeedsYou` on `needsYou`, captions at the `micro` role or larger, and a hover naming the whole project and its key,
  `dark-army — ⌘1` (`ProjectRailRules.tooltip`); ALL, + and Lead Agents name themselves.
- **The first run, centred**: while no folder of the person's own is enrolled the checklist is the wide pane (`FirstRunChecklist.centred`,
  `docs/first-run-checklist.md`) and the board is covered (`boardCovered`).
- **Increase Contrast** (`colorSchemeContrast == .increased`): `Theme.line` draws as `control` and `Theme.muted` as `text`, resolved by the appearance AppKit
  draws under (`Color.increasedContrast`), so every alias follows.

## The pointer is an affordance too

`Cursor.swift`: `.clickable()` is a transparent overlay owning a `.cursorUpdate` **tracking area** — not `onHover` + `NSCursor.push()/pop()`, which leaks here.
The overlay's `hitTest` returns nil. Only drawn controls get it.

## A refining card's window says what its tile says

`CardWindowView.statusSection` draws `BoardCard.refiningLine` (the tile's words, one rule, off the daemon's `refine_state` alone, no optimistic press) with the
refining caret, then `batchPlanningLine`; the unplanned note is the line under the top row, once. Pinned by `host/tests/test_card_window_refining_status.py`.

## The Agents page

The sidebar's **Agents** (`WindowPlace.sessions`, `RailLayout.LeftPane.agents`, `AgentsPage`) lists every session of the projects the sidebar shows: Autopilot,
Active, Recently finished, Abandoned, an empty group left out (`AgentsPageRules.groups`). The rows come from `FleetFold`, so the Chief, Lead, Support, Delivery
and Scout Agents' own sessions stay out by its one rule, helpers or not. Live rows stand in start order and never move; the records stand newest first. Only Abandoned starts rolled up. A row
names its project where the list mixes several. The sidebar's number is the live sessions listed. A press opens the agent over the page and Back returns to it,
with that row in view (`WindowNav.lastAgent`); with an agent open the arrows walk the page's rows. A row's `⌗` and `↗` never change the project filter, which
would take the other projects' rows off the list. A row the daemon marks `can_reopen` has **Open in terminal** beside it, and a refusal is said under that row.
With nothing to list it is a `LookEmptyPage`. The phone's list is its Agents tab (`docs/phone-contract.md`, *Five tabs*).

## The Terminals view

**The Terminals view** (the sidebar's *Terminals*, `RailLayout.LeftPane.terminals`, `TerminalsPane`): every hosted terminal in the board's place. Above the output stand
one row of tabs (36 pt) and one slim line (26 pt, under a 2 pt margin) and nothing else (`TerminalFrameView.topInset`). Summary, card, chat, Stop, Low priority, the local model and the hand check
are one press away on the agent's page (*Open agent*). No Lead Agents tab is listed (main, extra or the Chief Agent's, helpers or not: `CommRules.isMissionRow`, in
`TerminalTabs.entries`); the agent places are drawn whole on this frame (`missionShown`).

**The slim line and what lies over the output** (`TerminalFrameView`, drawn by every `TerminalPane`): name, project, card, branch, then *Connecting*, *Live*, *Reconnecting* or
*Ended*; the size and *click to type* are its hover help. Line and output are one frame with round corners, 2 to 6 pt from the edges (`TerminalMargin`): the margin is the part
of a letter that would not fit anyway, so it costs no column and no row. Whatever comes and goes over a running terminal is an **overlay**, so no size is sent to the pty and the agent's
screen never repaints for it: queued messages at the top (`MessageQueueBand`), the stream's note at the foot (`TerminalNoteHold`, else *Reconnecting. The screen repaints
when it is back.*), a 2 pt ring in the margin while the caret is inside, and **the waiting question** (`TerminalAskBar`): `AgentAskView` on one glass bar, 18 pt from the sides, 12 from
the bottom, at most 720 wide and 60 % of the height, then it scrolls. It keeps no answer (`AskPresses`). While the terminal has the caret the bar takes no key and draws no
hint. A mouse press or a typed key in the terminal folds it to *Answer here*; a caret the pane took by itself does not, and a new question opens it. **A key belongs to one of them.** The bar takes the keyboard only by a press on it (*Answer
here*, or beside its answers), and the terminal lets go of the caret first (`TerminalHandle.letGo`); nothing in it has a window-wide shortcut. While it has the keyboard the
pane claims no caret (`askHolds`), also when the window comes back to the front. Escape on the bar gives the terminal the caret (`lookKeysLeft`), and that Escape held down
is not typed at the agent (`TerminalFocus.stillHandedOver`). A question that goes away with the keyboard gives it back to the terminal, where nobody else has taken it
(`TerminalHandle.back`); for half a second after that no typed key reaches the agent (`TerminalFocus.quiet`), and while nobody has it, an answer on its way included, no letter or Return is a key of the window's (`meantForQuestion`). So too when another question follows: that one waits for its own press. A Lead's terminal has the same bar. An ended session has one row under it: *Close terminal*, by the one close
question below, and, with a `workReport`, *Open the report*.

**The pages** (`TerminalsPage`): not heard yet, no terminals open (with *New terminal*), all of them in windows of their own, a project whose folder is not known (*Show the
project* opens Settings ▸ Projects), and git with no project chosen, each in its own words. **Git** is one toolbar button that says whether it is on: `ProjectGitPane` under
the same tabs, for the shown tab's project, else the sidebar's one: the checkout's branch, upstream counts, operation in progress, changed files and one file's diff against
`HEAD` with its line numbers (`ProjectGitDiffRows`; `GET /api/project-git`, sealed kind `project_git`; the phone's Files screen). *Open in editor* hands the file to VS Code, else the Mac's text
editor, and never runs it. The page is called *Changes*. A press on a tab goes back to its terminal. **New terminal**'s own tab is shown when
its row comes, unless another was chosen meanwhile (`AdhocArrival`).

**One voice.** The daemon keeps one session as "being read" (`panel_terminal`), so `TerminalBeat.shared` alone sends it: panes and the standing chats
(`MissionFocusHeartbeat`) only say *shown*, *used* and *gone*. It names the pane used last in the window with the keys, else in the one that had them last, a terminal
before a chat where none was used, and forgets a closed window's panes itself (`closed`); at once on a change and every two seconds while something is read. Hidden and covered say `""`; a hand-over between two panes never does.

**A terminal in its own window** (`TerminalWindows`, *Move to a new window* in a tab's menu, never a Lead's): the panel's process and `DaemonClient`, at least 480 × 320, at
most six, the seventh refused in words under the row. One session is drawn in one place: its tab leaves the row, and any other place says *This terminal is in its own window*
with *Show the window*; a Jump brings that window forward. ⌘W or the red button puts the tab back and ends nothing; ⇧⌘W asks there. `KeyMonitor` gives such a window its
terminal's keys; only the text size and New Terminal reach the main window (`TerminalWindows.commands`). Both hide paths call `forceClose()`, and `seenNow()` counts it.

**The tab row** (`TerminalTabRow`; rules in `TerminalTabRules.swift`) is shared with Lead Agents. A tab is 196 × 32 pt in a 36 pt row, 3 apart, corners 9: face
(`LookFace` 18), state mark (`Entry.mark`), project's two letters, name, and a 20 pt × always drawn. The row scrolls to the chosen tab; tabs past the right edge
stand behind *N more* (waiting first); **+** opens New terminal where `AdhocSpawn` offers it. VoiceOver: one button per tab (`TerminalTabs.spoken`), menu as
custom actions; on the keyboard ← → show the next, Return opens the agent. **Waiting tabs come first** (`TerminalsScope.ordered`, failed and question included,
else `entries`' order; the phone's is unchanged). `OrderHold` holds the drawn order under the pointer, a scroll, a menu, a rename or a question. A new order
never changes the shown terminal (written into `terminalsSession` once drawn); closing the shown tab shows the right one, else the left.

**One close question** (`TerminalCloseRule`) for ×, the menu, ⇧⌘W and ⌘W, a `lookAsk` at the tab (*Keep it* filled): with `can_close`, *Close Vex's terminal?* saying what
happens to the card (`CardFate`; In progress: finished, or back to Backlog if nothing was built; put back by hand but still this session's: to Done; a running goal, a Done card and one only being planned stay); else with `can_stop`, *Vex is still working*
(*waiting for your answer* over a permission), *Stop Vex*; else no question and the line under the row says why. The press reads the row again by session id (gone says
so, a new case asks again; a tab that leaves under its question says so under the row until the next press; one already closing or stopping, or a rename in progress, is
not asked; an ended session is asked about like any other, on a tab, in its own window (`TerminalCloser`) and on an agent's page alike) and uses `RowActions.closeTerminal` / `stopNow`; no process is signalled. A refusal is `LookRefused` under the row, *Try again* only where `RefusalRecovery`
offers it. **Menu**: *Open agent*, *Open card*, *Rename…*, *Reset name*, *Move to a new window*, *Close terminal…*; a name is this Mac's, 40 characters at most, the default name never stored
(`terminal_tab_names`, `panel-position.json`). **Keys**: ⇧⌘W is `WindowCommand.closeTerminal` (`closableTab`); the File menu's ⌘W asks instead of closing with the caret
in a closable terminal and does nothing over a question (`WindowMenus`); a pop-up of the main window keeps every key (`KeyRouter.popupKeepsKeys`).

**Lead Agents has up to four terminal tabs** (`MAX_MISSION_TABS`; `mission_tab_open` / `mission_tab_close`, both phone tuples), the same row in the fixed order
main, then as opened. Its **+** is a menu *New conversation on* where the Mac offers the local model; Support Agents' stops at two, the Chief's has none. **Chat
| Terminal** is the toolbar's switch (`docs/context-panel.md`, *Comm talks to Lead Agents*). Only an extra tab has a × and *Close terminal…*: `Close this Lead
Agents terminal?` / *Its conversation ends. This cannot be undone.* (a confirmation dialog on the phone). Its menu: *Rename…*, *Reset name*, *Chat*, *Terminal*,
*Close terminal…*. The main Lead ends from *End Lead Agents…* in its chat's `···`, which asks `End Lead Agents?` `[Cancel] [End]` (`LeadEnding`, `CommRules.endQuestion`, both platforms); `mission_snapshot()["tabs"]` carries id,
session, alive and opened-at, never a handle; Send goes to the chosen tab.

**The Delivery Agent** has one tab and its own row under Agents (`WindowPlace.delivery`, ⇧⌘D): no + and no ×. **The Delivery Agent and the Scout Agent have the
Chief Agent's window**: the conversation in the middle, or one line and an Open button while the agent is not running (`StandingPlace`), and a side panel in the
Chief column's slot (`AgentSidePanel.swift`): the steps of the work (`DeliveryStrip`, the `factory` section), or the Scouting page with its search, Refresh and
freshness in the panel's header. The button, ⌥⌘0, the widths, the floating form and what is remembered (`chief_column_flips`) are the column's own; it is closed
at first. A press that names Scouting opens it. ⌘⏎ presses the page's button only while the panel is open and neither the message field nor the terminal has the
keyboard. Above the message field one quiet line says the Chief Agent is the better way, with **Ask the Chief Agent**; it stops nothing.

**A tab can be renamed on the Mac and the name shows on the phone**: right-click, *Rename…* turns it into a field
(Return or clicking away keeps, Escape cancels), *Reset name* goes back to `main` / `#2`. Dark Army keeps the name in the Lead Agents record
(`rename_mission_tab`, the `mission_tab_rename` action — the panel's route, and a paired phone's on both sealed doors since 3 Dec 2026;
`mission.clean_tab_name`, one line, at most 24 characters) and publishes it as `mission.tabs[].name` and `mission.main_name`, `""` for the default; a closed
tab's name goes with it and a fresh main terminal keeps both. Both clients draw it through the byte-pinned `MissionTabRules.label(_:tabs:mainName:)`. The first
build kept names in `panel-position.json` (`mission_tab_names`); the panel sends any it finds once and clears the key.

**The chat stays smooth while typing and scrolling** (6 Dec 2026, `plans/2026-12-06-comm-chat-typing-scroll-lag.md`). `MissionChatPane` observes `CommRowFeed` —
its own session's row, asks, `visible` and the dictation flag, published only when one moved — never the client. Drafts persist after `CommDrafts.persistDelay`
and at once on send, on leaving the chat and on `PanelExit`. Both Markdown parses are memoised by source (`Markdown.blocks` / `inline`, `NSCache`, both copies).
`CommChatRedrawTests` pins the counts.

**The answer bars observe no client** (7 Dec 2026, `plans/2026-12-07-answer-bars-own-agent-only.md`). `AgentVerbBars` and every bar in `RowBars.swift` hold the
client for presses only (`let client`) and read dictation and rebuild from `client.answerBars` (`AnswerBarBox`, fed from `context`'s `didSet`, published only
when a fact moved). `AgentVerbBars` is `Equatable` on `CommAnswers.steady` (the row's clocks and meters left out, closures excluded) and the client's identity,
and each caller applies `.equatable()`, so a frame about another agent redraws no bar. `RowActions.pruneSending` and `pruneAnswered` publish only a real drop,
as `pruneStopping` and `pruneWrapping` already did. `AnswerBarRedrawTests` pins the counts. A view's first frames may redraw until SwiftUI has built its
comparison plan; tests build it at once (`docs/machine-load.md`).

## One state mark

(`plans/2026-12-06-one-state-mark-everywhere.md`.) Every agent wears one small mark wherever it appears, on the Mac and on the phone: **`!`** needs you, **`▸`**
working, **`◦`** idle. The rule is `AgentStateMark.swift` (Foundation only) and the drawing and colour are `StateMarkView.swift`, both copied **byte-equal**
into `ios/BobPhone/` (`test_agent_state_mark.py`, which also runs the table under `swiftc`). `TerminalTabs.State` forwards `glyph` and `word` to it and
`TerminalsPane.colour` to `StateMarkView.colour`, so no other file holds a glyph or word literal or chooses a state colour.

**The mapping.** `AgentStateMark(bucket:)` over the bucket name the snapshot filed the row under, which is `categorize()`'s answer as the daemon published it:
`waiting` is `!` / *needs you*, `running` is `▸` / *working*, `sleeping` is `◦` / *idle*. A `finished` or `abandoned` row is a record, not a live state: **no
mark**, it keeps its word (`done`, the daemon's `finishWord`, `dead`). The mark adds no state and decides nothing a second time; the BrandBar count of agents
that need you is unchanged. The colours are `Theme.needsYou`, `Theme.phosphor` and `Theme.faint`, chosen in `StateMarkView.colour` alone. The mark is
accessibility-hidden everywhere: each surface's spoken sentence already names the state, and no glyph is spoken.

**The fourth mark.** **`✗`** / *failed*, in `Theme.needsYou`, is the waiting bucket wearing the daemon's `waiting_reason: failure`
(`docs/session-state-contract.md`, *The waiting row says why*). Only `AgentStateMark(bucket:waitingReason:)` yields it; `AgentStateMark(bucket:)` does not, so
the row still counts and sorts as needing you. The Mac's terminal tabs, Lead Agents' tabs and the list beside the Chief Agent draw it, and a
face there wears the coral ring (`LookFace.State.failed`). The rule ships to the phone, and none of the phone's
screens draws it yet.

**Where it is drawn.** Mac: `ProcessRow` (a fixed 10pt slot before the STATE word, the header reserving the same), the project tab strip and the Terminals
project tab (`!` when a tab holds an agent that needs you), the list beside the Chief Agent (`AgentsColumn`), the fleet map (beside the name), the agent
detail header (mark and the shared word), and the board card: the live agent row, the compact line's `NEEDS YOU` / `WORKING` (decorated at the `Text` only, so
the pinned word order and the spoken sentence stay plain), the opened card and the card window, and the project rail's tile (`!` beside the waiting number, `▸`
for work, on a `Theme.bar` notch in place of the red disc and the green dot). Phone: the Agents rows, Needs you's rows and ask cards (the face's own ring,
`LookFace`, under a heading that says the state on Agents), the agent sheet's status line, the board card line and the project chip (`!` beside the waiting
number, `▸` for work, in place of the red pill and the green dot).

**What went, because it only repeated the mark.** The 2pt red edge on a `waiting` row (Mac and phone), the red dot beside a project tab's `!` and on the
Terminals project tab, and the amber ring round a waiting agent on the fleet map. That ring came back on 2026-12-21 as the Map's four-state `FleetRing`
(working, waiting on you, failing, resting), worn by every face with the state mark kept beside the name; it no longer only repeats the mark. The detail
header's state word takes the shared colour.

**What deliberately stayed.** The red edge on a Mac row that is *not* `waiting` yet holds an open ask (`attention && category != .waiting`: a permission prompt
or card on a `running` row, or the 5s dwell), because the three-state mark cannot say it and the row's STATE keeps telling the truth. The 3pt red edge on every
Inbox entry and the 2pt one on every Needs you row: there the red marks membership of the list, not one agent's state. The portrait's `StateRule` (a pinned,
glyph-less line under a face). The BrandBar count. `CrewBand`, whose helpers have no bucket. A failed turn's own glyph lives in `AgentStateMark`, never in a
view.

**The rule for the next change:** no surface spells a glyph, a state word or a state colour, and none re-derives a state; it builds an `AgentStateMark` from the
row's bucket and draws `StateMarkView`.

## The History tab's layout

(In the new look since 27 Dec 2026.) The page draws no bar of its own: `PlaceBar` holds 7, 30 or 90 days (`segments`), Claude and Grok (`menu`; the last one
cannot be turned off, Codex is always included) and how old the answer is. **The project is the sidebar's** (`ProjectRailRules.follow`): one chosen reads that
one; several or none read all, and the line says "All projects".

In order: the headline and its line; **What to do next**; the daemon's figures as cards; *Cards finished per day* (pointing at a day lights its bar and names
it); the trend chart, 180 points high, with its release lines and shaded spans; *Where an average card's time goes* beside *Tokens per finished card*; *By
project* (a click chooses it in the sidebar, a second shows all), *By model*, *Helpers* (the project's own list under a project, never the machine's), *Skills*,
*Rhythm* and *Limits*; the acceptance and footnote lines. Two columns from 700 points, three for the panels from 1,000 (`HistoryDeskLayout`). Every word and
number above the panels is the daemon's.

**The findings.** Only the first button drawn is filled, whatever its verb, and ⌘⏎ presses it (`InsightsFindingRules`). The first finding shows up to three of
its cards; a click opens any other, never the pointer, so a row does not grow under it. With no finding there is no box. *Review & merge all* opens the Board on
Done with its bulk question up. Coral is "waiting for you" and nothing else; money is never a warning.

**Reading.** The two reads are two `Fetched`: one that fails says so in its own place and the other half stays; no database yet is an empty page; leaving during
a read is no failure; Refresh reads again inside the ten minutes. The phone's History puts the same insights above the week (`docs/phone-contract.md`); the week
keeps the same money (`LedgerWeek`) in a large title, a two-by-two tile grid, the chart with an axis and an average line, a bottom panel of a tapped day's cards
(drawn in the view — `.sheet(` is capped at two in `test_phone_sheets.py`) and the costliest cards; its payload is sealed and carries no card title, so a card
is named by its id.

## The dashboard is live and follows the project rail

`plans/2026-12-06-dashboard-live-control.md`, Phase 1. The dashboard (`DashboardView.swift`, `DashboardRules` in `DashboardModels.swift`) is a page to keep
open: it shows the rail's project choice and keeps time.

**The dashboard fills the wide pane only (21 Dec 2026):** `dashboardOpen` dims, blocks and hides `widePane` alone, so the Chief column is never covered.

**With a `work_road` section** the page is the answer band, the Map box across the page (the road, or **Team**, the org chart: `docs/fleet-map-contract.md`,
*The road*), three gauges (agents working, this Mac, spend), the limits, and the machine boxes. The strip and the stack below are for a daemon without it: the
road holds their counts.

**The layout without it.** The answer band (*Answering in place*); a 56pt strip of five counts (needs you, working, to review, spend, machine;
`DashboardDense.cells`); the Map (`DashboardView.mapPanel`, `PanelView.dashboardMap`, compact) beside a 408pt stack; then machine and the five sessions using
this Mac most; below the fold the census and the local model. The stack is Under way, Recently landed and the limits, drawn in the lists' own box, with a list's
"show all" on its title line. The bottom row is three equal parts (`DashThirds`): machine takes two, as **the heat hour** (`HeatHour.swift`): a sentence saying whether
there is room, then a row of sixty blocks a reading, one a minute (its highest reading, offline amber); the pointer on a minute turns every figure into that
minute's; under 744pt it sits above using this Mac. The chip and fan figures
come from `machine_sensors.py` through the vitals history alone, never the `vitals` section. The band and the counts stand above the fold of a 1440×900 window
and the Map starts under them (`DashboardDense.bandHeight`, `foldBudget`); the rest is the page's one scroll. Under way and Recently landed stand beside the
Map; the live fleet, Lead Agents, the pipeline and the jumps stay gone. Under way lists the In-progress cards not queued, with the daemon's `run_estimate`,
Recently landed at most four cards (finished ones awaiting review, then planned Backlog ones). The needs-you cell keeps its number, and its press is ⌘J's
(`NeedsYou.next`). Every card verb opens the card window and sends nothing (`PanelView.dashboardCardVerb`), and the dashboard's only writes are the band's
answers, through `AskPresses` (its Dismiss is closures the panel hands in). Recently landed offers Start only where the tile would (`DashboardDense.canStart`).
**A row's verb is an outlined icon** (22 Dec 2026): a `DashboardDense.verbBox` (24pt) square, a 1pt border, no fill, the symbol from `CardActionWeight.icon`,
the action and the card in the tooltip and the accessible name; amber only on Answer, grey otherwise. A worked-on card (`being_worked`) draws the words "in
progress" and no button. Where the words no longer fit, the strip takes two lines. A strip list holds 8 rows, then "N more on the board". Presses count
`dashboard_item_pressed`. A session row in either using-this-Mac box opens the session it names, through `PanelView.pressMissionRow` like a face on the Map,
never the tab chosen last.

**The scope is the rail's, and nothing else's.** `PanelView.dashboard(inbox:)` hands it `boardMirror.projectFilter` and `snapshot.board.projectNames`; the call
site keeps its pinned spelling. There is no scope control and no persisted key of the dashboard's own: the choice survives a relaunch because it is the rail's
(`board_projects`). `DashboardRules.inScope` is the board's sentence — nothing chosen shows everything, so a nameless row shows only under All — and `scoped`
filters Needs you, the live fleet and the cards, order kept. `PanelView`'s `inbox` and `liveRows` stay whole: the bar's count, the attention dwell and the rail
read them, so the dashboard filters its own copy and never the source. The toolbar's line under the title names the scope, as on every page.

**What stays fleet-wide, and says so.** The machine charts, the limits, the spend cell and Lead Agents have no project on the wire (spend is priced store-wide,
limits are per account). While a scope narrows the page (`DashboardRules.scopeLabel` is not "All projects") each carries the small words "all projects". The
working cell counts the scoped rows and their helpers (Lead Agents' under All only).

**The limits are dials, and the top bar carries their rings (21 Dec 2026).** The dashboard's limits panel is `UsageDialRow(place: .dashboard)`: one dial per
account, the reset line short ("resets 22 Dec", the time only today, `UsageDialRules.shortReset`) so nothing is cut off. The top bar carries one small ring per
window (`LookRings` in the window's toolbar: account letter, ring with the elapsed time a dot on it, figure, window) on every view. `ViewThatFits` tries all,
the busiest four, the busiest two, the busiest one, then "+n" (`UsageDialRules.topBarCandidates`; the fullest windows, kept in account order); the compact
toolbar shows the busiest one. A press on a ring opens the same row of dials in a popover (`UsageDialRow(place: .topBar)`). `UsageDialRules` is the only source
of tiers and thresholds, and a dial opens `UsageDialDetails` through `UsageDialButton` in both places (`usage_dial_opened` carries `where`: `dashboard` or
`top_bar`). Unpinned details stay while the pointer is on the dial or on them (`UsageDialRules.keepsOpen`, asked of the pointer's place, never the dial's hover
alone), a dial under open details stays shut, and no line in them is cut: it wraps.

**"+ Terminal" is a "+" beside the rings.** The last thing in the rings' capsule (`LookRings.newTerminal`), on every view, with the hover text `+ Terminal`,
spoken as New terminal. It is drawn only where `AdhocSpawn.shouldOffer` allows (absent, never inert). Its New terminal sheet hangs from `PanelView.scaffold`,
not the Chief column, so it opens with that column hidden, and each open sends `new_terminal_opened` (`place`: `top_bar`). A bar too narrow for every view
segment folds them into one menu (the shown view ticked, the terminals count kept while it fits, else one glyph); there the tally shortens, Rebuild becomes a
glyph and the speed-up pill cuts its line, then keeps only Stop, rather than push ⋯ off or run under the window's own buttons.

**Nothing waiting is hidden silently.** The band lists the chosen project's asks and says "+2 elsewhere", whose press shows all projects; with none of its
own it reads "Nothing needs you here" beside a plain "2 waiting in other projects" button; the needs-you cell counts every project and says "2 elsewhere", stays
amber while anything waits anywhere, and the bar's count stays fleet-wide.

**The clock is a leaf.** Each wait (a card's age from `InboxItem.since`; undated draws nothing), each running age (the fleet, from `Agent.startedAt`; undated
draws the table's dash) and each held answer's seconds left are one `Text` inside its own `TimelineView`; a card's age stands still while the window cannot be
seen. Never a `ForEach`, a panel or `body` (`plans/2026-12-05-panel-redraw-speed.md`).

**Every press leaves a way back.** A press on the dashboard (a tile, a row, Lead Agents, a pipeline box, a jump, the elsewhere line) sets
`PanelView.backToDashboard`, the board and Inbox included, and the top bar draws a ‹ at its leading edge, after the traffic lights and before the mask, "Back to
dashboard" on hover and to VoiceOver (`BrandBarRules.showsBackToDashboard`: came from the dashboard and the dashboard is not up). Its press is
`returnToDashboard()`, the same path as Escape and each view's ‹ Dashboard. Any bar press ends the way back, and so does the board coming back by its own route
— except the pane change the press itself made (`dashboardLanding`, `BrandBarRules.keepsBackToDashboard`).

## The list beside the Chief Agent

`AgentOrder.groups` (pure) and `AgentsColumn`, on the Chief Agent's page, where
they are the column's whole content: his queue stands in the middle, not above them.

- **Groups, empty ones left out:** *Needs you* (every live agent the Needs you
  list has an entry for, Leads too; longest wait first, unknown last), *Leads*
  (tab order), *Working on cards* and *Reviews and others* (newest start
  first), *Idle* (last quiet first) and *Recently finished* (the daemon's
  order); the last two fold, for the window's life. A group's number is what
  it holds. Hand-checks and cards are not agents and are not here.
- **What it asks** is its first line: the question's own words, or *Wants to
  run a command*.
- **Nothing moves while somebody aims at it** (`OrderHold`): the pointer over
  the list, a menu or a scroll begun there, its own Undo. A held agent that
  starts to wait turns coral in its place.
- **Tiles or Rows** is `agents_look` in `panel-position.json` (missing or
  unknown: tiles); two columns of tiles from 380 points. Over the page, under
  1,100 points, it opens as rows and saves nothing.
- **The filter** shows one project (a Lead stands under each of its own), says
  who waits outside it, and is not saved.

## The right column draws no Needs you list (21 Dec 2026)

`plans/2026-12-21-remove-chief-column-needs-you.md`. The Chief column's Needs you block (heading, **Dismiss all**, one row per entry) and `InboxView.swift` are
gone; the column reads his head, his own question, the **Queue | Chat** switch and one side. `Inbox.swift` stays: it feeds the tally, the Dashboard's band and the coral count's
list, `open(item:)` and the phone's byte-pins.

- **Where a waiter is reached on the Mac:** the menu-bar strip's count, banners (a tap opens the agent), the Map's faces, the Dashboard's band and needs-you
  cell, the coral count's list, the rail tile's `!`, the board card's live-agent row, the Terminals tabs' `!`, and the top bar's tally.
- **The tally's rule:** `BrandBarRules.tallyTarget(inboxItems)` is the ranked inbox's first entry; the press (`openTopWaiting`, read at the press, board first,
  then `open(item:)`) opens it, stamps `PanelVia.inbox`, and the tally is plain text, no button, when nothing waits. The palette's "Needs you" takes the same
  route.
- **Dismiss and Dismiss all are on the Mac again** (`inbox_ack`, card c00a7fec; they were phone-only from 21 Dec 2026): a 24pt × per entry (`.help("Dismiss")`,
  spoken `Dismiss, <title>`, also a VoiceOver action), 5 s Undo (`LookPresses`), and **Dismiss all** reading `Dismiss N?` before it acts, disarmed by a changed
  or closed list. Both lists under *Needs you lists* draw them through `NeedsYouDismiss`; a permission ask has neither, and an older Mac (`inbox.available`
  false) draws no control. The counted values are `inbox_dismiss` / `inbox_dismiss_all`, `via` `inbox`.
- Pinned by `test_chief_column_no_needs_you.py`.

## Queue and Chat (`ChiefSides.swift`)

The words and counts are `ChiefPaneRules`, byte-equal with the iPhone's file: `Queue · 3`, `Queue · 2 · 1 snoozed`, `Queue · 0`, and `Queue` alone before the
first picture. Queue stands left of Chat, also at zero; the count is coral only on the side not chosen, while an awake question waits, he does not ask and
Increase Contrast is off. A narrow column drops the snoozed part, which VoiceOver and the hover keep. The side picked (`MissionTabChoice.chiefSide`) starts
on Chat, is one value for both places and is never written to disk.

- **The column**, away from his page: the head, his own question (at most half the room, scrolling within itself), the switch, one side.
- **His page**: `ChiefMiddlePage` draws the switch over the whole middle, a closed conversation included, and the column is the agents list alone. On Queue the
  middle holds his question, the queue (720 points wide at most) and the held line; under the dashboard it is clear.
- **One side is mounted**, never hidden: a mounted chat says it is being read and a mounted terminal owns the pty's width. What is half written lives outside
  the views (`ChiefQueueDesk`, `CommDrafts`, `AskStepsKept`). An answer held on the hidden side is offered by the window's Undo toast.
- **The toolbar's Chat | Terminal** on his page is lit for neither while Queue shows; a press on either goes to the conversation drawn that way.
- **Which side a press lands on:** opening the marked column, or a notification naming his session with no view, goes to Queue while awake questions wait and he
  does not ask (`ChiefSideRules.landing`). Every press about talking to him, or naming the chat or terminal, goes to Chat. The sidebar, the palette, the Map and
  Back keep the side last picked. On his page the column button carries no mark.

## The chat holds still under a reader (22 Dec 2026)

The window is the last hour or so, or what **Load more** asked for (`docs/comm-composer.md`, *Load more*). Scrolled up, it is held at the first drawn bubble (`CommChat.firstShown(bubbles:shown:heldFrom:)`) and `CommPlaceKeeper` keeps the topmost visible
message at its height on screen through any layout change, a bar or a queued question above included, by moving the chat's own scroll just before the frame is
committed. Where the end comes to them (room opening below), the scroll view may take its new size after the geometry has reported it, so the arrival waits for
those sizes (`CommPlaceKeeper.whenSettled`) and is dropped when the end is still out of reach at them, when they scroll, or on a release. That arrival is only
the quick way: **where the chat rests decides**. After each settle a reader who rests within reach of the end, or whose own last move reached it
(`CommChat.reachedEnd`, `CommChat.restsAtEnd`, `CommPlaceKeeper.confirmRest`), counts as at the bottom, so the button and its count go and, where the end has
moved on since, the chat follows. While a follow is still owed and the view has not moved, a second report of the same growth is not
taken for the reader leaving (`CommPlaceKeeper.owesEndUnmoved`). macOS 14 keeps the foot row's signal. A button on the line above the message field (`↓ Newest` / `↓ n new`,
`comm_newest_pressed`) or ⌘↓ takes them to the newest; their own send and a session change go there too (`ChatHoldsStillTests`).

## The Queue column

A queued card (`queue_state`) keeps its stored column and is drawn in **Queue**, between Backlog and In progress, on both boards. The Mac composes what each
line says: `queue_place` (1 = next, per project), `queue_ready`, `queue_wait`, and `board.queue_lines` (queued of the limit, the waiting cards as a number of their own, places taken). The order is
`board_queue.line_order`, the drain's own: ready scouts, ready code, then the cards that cannot start, so **the lowest card that can start is the next one**.
`queue_column_supported` absent (an older Mac) draws the board as before.

One group per project, the next card at the bottom, every card listed (`BoardQueueLine`, byte-equal on both clients, which also works out every move's
`before_id`). On the Mac an update redraws only the cards it changed (`BoardQueueCell`). In the lines view a project's lines are built five at a time, once they come within a screen of what is seen, and then stay (`QueueLinesNear`); until then an empty space of their exact height. A card revealed, chosen or asking is drawn wherever it stands. A line says its place, `Next`, the card's marks and, for a card that waits, the Mac's words. The Mac's line has Later, Sooner and Take out, drag
and drop, a context menu and VoiceOver actions; a drop from Backlog or Prep joins the queue (`BoardQueueDrop`). The Mac's row is absent without
`queue_column_supported`, as is the phone's; the phone's move buttons are also absent without `queue_writable`.

## The board shows columns or one stage

`BoardColumnsRule` is the whole rule: the order (Prep, Backlog, Queue, In progress, Done), what stands open at a width, and the words of a drop. The columns
take their width from the room, never from a card, so nothing scrolls sideways. An open column has at least 250 points (In progress, Done) or 220; a strip is
44. As room runs out Prep becomes a strip, then Backlog, then Queue; below 672 points, or in a window under 1,000, the board shows **one stage** and a row of
five choices. A strip made by the width and one the person folded are two states: only the fold is stored (`board_column_flips`; absent is every column open, an
empty list is Done folded). A pressed strip, a reveal and a map link open their column whatever the width says (`BoardState.show(stage:)`), and the next in line
gives way.

- **What waits for the person stands first** in every column but Queue and Done (`BoardStageRule`, by `CardStateReading.waitsOnPerson`), above epics. **Done
  is the exception**: it stands in the iPhone's bands (`CardStateRule.doneOrder`), merging or in review, in line by place, what needs the person, ready,
  finished, with no headings. A card there that needs the person is marked and counted as in any column, and its folded end never holds one. While a card is
  dragged, a menu or question is open or a press is held, the order on screen stands.
- **Every number on a heading is the cards under it** (`BoardVisible`); the coral one is this column's cards in the one need-you list
  (`BoardState.needsYouCards`, from `NeedsYou`).
- **Queue** opens at its foot when it is longer than its column (`BoardFoot`), and a card that joins above moves nothing. Each group says how full it is, how
  many work of how many places, and has *Agents at once*: presses within a second go as one, and a number not taken in 15 seconds is said. A dropped card stays
  where it was put until the board reports it (`BoardQueueRules`, byte-equal with the iPhone).
- **A column under a dragged card lights up and says what letting go does**; a strip opens after half a second, and a stage's choice takes a drop too.
- **Cards or Lines** is in the toolbar while it has room, and in Settings.
- **View** is in the toolbar at every width (`PlaceMenu.shrinks`): *Show cards in epics*, the switch Settings ▸ Board has (`docs/epics.md`, *Clients*), then *Sort cards by* and *Turn the order round* (*The order inside a column*). Below 1,000 points of toolbar it is its icon and the bar's parts and the rings close up; below 900 (`WindowLayout.menuBarSegmentsFrom`) *Cards or Lines* leaves the board's bar too, so everything fits down to the toolbar's 508 points, with a project filtered or not.

## The order inside a column

One choice for the whole board, in the **View** menu and Settings ▸ Board ▸ *How
the board looks*: Score (the default), Epic, Name, Date added or Project, each
of which can be turned round. Preferences `board_sort` / `board_sort_turned`.
**It changes only what is seen**: the Queue's places, the drain and every card
read keep their own order, and each queued card still shows its place.

- **The rule** is `BoardSort`, byte-equal with the phone's
  (`test_mac_board_columns.py`): ties keep the board's order (score, place,
  date, id); a card with nothing to sort by (no score, epic, title, date or
  project) is last either way; inside an epic the best score stays first. Score
  the usual way round runs no sort.
- **Where it applies**: `BoardVisible.compute`, once per change of cards or
  choice (`BoardSort.Memo`, one per column). Waiting cards still stand first;
  the Queue is sorted inside each project; Done keeps its bands, an unread
  close leading, and its folded end keeps the sorted order.
- **The View menu leaves Project out** while one project is chosen, unless it
  is the choice. With another order the title line says it ("sorted by name,
  turned round").
- **Epic with epics hidden** puts an epic's cards together, says its name on
  each card (Queue lines too), and leaves cards without one last.
- **Ranking by hand works only under Score, the usual way round**
  (`BoardState.ranksByHand`). Otherwise a drag inside a column leaves the card
  where it was with one line saying why, a drag to another column moves it with
  no slot, no insertion mark is drawn, Move up and Move down are absent and a
  Queue trade is refused. Joining and leaving the Queue, *Do next*, *Sooner*,
  *Later* and a drop on an epic's heading work as before.
- **A new choice sends every column to its start**; the Queue opens at its foot
  only under Score.

## Above, beside and at the end of the columns

Every line is absent where it has nothing to say, and none repeats another.

- **The project line** (`BoardProjectLine`), with one project chosen: its Queue figures, *Agents at once* (the Queue's own counter), *Separate folders*, *Start
  the planned cards* behind one question, and Outcomes in the dots. The Queue then draws no heading for it.
- **The goal line** (`BoardGoalLine`): the running goal, its step and time, *This goal* or *All cards*, and its page. A goal that ends lets go of the board. Its
  cards stand among the others; the column says nothing more.
- **Merging several** is held with Undo, then sent one by one, each card read again (`BoardState.reviewMergeAll`). Its result (`BoardMergeRun`, the iPhone's
  `MergeRunRule`) stays until the person closes it.
- **Done ends in** *Branches with no card* (`BoardBranches`; a closed Done says how many), then Merged today and the older ones, folded (`BoardDoneTail`), a line
  each; a search opens them. A close nobody read, or a card with a button left, stays on top. *Clear finished cards* asks once, naming the count.
- **Ship** (`ShipPanel`) is the toolbar's box: a card for each project with something to send, the releases, then Live, beside the columns or over them; Escape or leaving
  the Board closes it. Ship, Ship all, End that run and Clear each ask once; the answer counts only while what was read still stands (`docs/deploy.md`).
  What a press there came to (`ShipNote`) stays until its × or the next such press, and holds the panel up when the last row has gone; with no row and no
  note `shipOpen` is false. Its line is `ShipWords.rowDetail`, the phone's: only cards are called merged.
- **An empty column** says one sentence and where its next card comes from, never under a search, before the first answer or while Dark Army is silent.

## Answering in place

In full: `docs/answering-in-place.md`.

## The strip's menu

A right- or ⌃-click on the strip opens it (`StripMenuWindowController`; `StripMenuRules` decides, `StripMenuView` draws): 360
points wide under the item on its own screen, scrolling inside when it is taller than the room. It is a non-activating panel
that can be key, so the app in front stays in front. The left click is unchanged.

**What stands in it.** "2 need you" or "All clear"; the first three entries of `NeedsYou.waiting(in:)` as `AskCard`s, whole, and "Show all 5" for the rest; who
works, with the daemon's own estimate where there is one; the toolbar's rings, which open the window with the limits; Show Dark Army, Settings…, the hour's
pause for notifications (it says "until 15:20" once the menu bar app has answered), Quit, and *Stop everything…*, which arms first (`docs/kill-switch.md`). It
has no text field: "Something else…" and whatever cannot be answered here open that entry in the window (`NeedsYouDoor`, kept until the window has its first
live picture). **It never says "All clear" from an old picture**: until the stream brings one (`DaemonClient.live`) it says "Loading…", and after five seconds
why not, with Try again.

**Answering** is `AskPresses`' and nothing else: the same wait, the same check before it goes, the same words when it is refused. Digits mark, Return sends what
is marked, ⌘Z takes back; a question that replaces another starts clean (`.id(ask.proof)`), without the keyboard. A permission has the keyboard only when the
person gives it. Escape closes the menu and never denies.

**Closing never drops an answer.** Escape, a click elsewhere, a Space change, a row that leads away, a second right-click, `hide()`, the red button and Quit all
go through one `close()`. A click on the strip is not "elsewhere": its own line arrives a moment later. A press still held stays held and is told to the menu
bar app (`held_press`: an id, the words already shown, the session, for a parked question its card's, `""` where the card has none), which posts its Undo; Undo comes back as that id (`undo_press`), and `held_press_ended`
takes the notification down or, for a refusal, says so in one. Opened again, the menu takes the notification back and shows the Undo itself. The words are never
logged. A panel that dies with a press held may have sent it, so its notification says "may not have been sent"; "already sent" only where the panel said so.

**It is not the window being seen.** `client.stripMenuOpen` keeps the stream open while the menu is up or an answer from it waits, and never sets `visible`, so
no terminal counts as watched and no notification is held back. `KeyMonitor` stands aside for it first of all.

## The new look's shared parts

Step 1 of the Mac redesign: the parts every later step composes, and one window that shows each of them working on made-up data. No other screen uses them.

**The values.** `design-system/phone-look.json` (the iPhone's colours and fills) and `design-system/mac-look.json` (the Mac's sizes, type and six fills)
generate `MacLook.generated.swift` (`enum Look`); `docs/design-system.md`, *The Mac's new look*.

| File | Gives |
|---|---|
| `LookRules.swift` | solid or glass, the Undo wait, seconds left, no Undo when an answer expires within 10 s. Byte-equal with `ios/BobPhone/LookRules.swift` from `enum LookRules {` down (`test_mac_look.py`) |
| `LookDesk.swift` | Mac-only pure rules (Always dark, the number keys, what Return sends, ⌘Z while typing, Delete on a token) and `LookWords`, checked against the iPhone's files |
| `Look.swift` | `LookColor`, `LookOptions`, `LookType` / `lookFont`, `lookGlass`, `LookGlassGroup`, `lookContrastEdge`, `lookFocusRing` |
| `LookControls.swift` | `LookButtonStyle` (main, outlined, plain, quiet, destructive; 24, 28, 34 points), `LookVerb`, `LookSegments`, `LookTag`, `LookKeys`, `LookFace` |
| `LookToolbar.swift` | `LookBarGroup`, `LookPillView`, `LookRings`, `LookSearchField`, `LookToolbar` |
| `LookCards.swift` | `LookCard`, `LookQuestionCard`, `LookCardKeys`, `LookEmptyPage`, `LookLoading`, `LookFailed`, `LookRefused` |
| `LookPress.swift` | `LookPresses` and `LookUndoToast`, `LookAsk` / `lookAsk`, `LookChord` |

**Rules the parts keep.**

- Glass is for the toolbar, pop-ups and the toast; cards, rows and questions are solid. Glass is off (the same shape filled solid with a `line` edge) on macOS
  14 and 15, under Reduce Transparency, Classic look or Increase Contrast, and under the page's *Solid*. `.glassEffect` lives in `Glass.swift` and `Look.swift`
  alone.
- Coral is only a person waiting. *Not answering* is a clear pill with an amber mark, and a destructive verb is red words on `raised`.
- A hovered or selected row uses `text` and `muted` (`subtle` and `needsYou` do not reach 4.5:1 there); coral words sit on `needsSoft`.
- Code and commands use `Theme.mono`, and nothing else does.
- A keyboard stop shared by several look controls sits behind the rows, in `.background`, never round them: round them, each one reads as focused and draws a
  ring. The list draws its one ring itself, on the chosen row (`SettingsSidebar`).
- **Messages.** Empty says what is missing and what to do; loading says what is coming, with a caret and no spinner; failed says what did not load, why, and
  *Try again*; refused shows the daemon's own words in amber, with *Try again* only where `RefusalRecovery.move` says `offerRetry`.
- **Taken back: Undo. Not taken back: one question.** A press is held five seconds (`BoardUndoOffer.seconds`); the same id pressed again drops the held one
  unsent, another id sends it at once, and a press expiring within ten seconds goes at once. So an id names the subject and the action. ⌘Z presses Undo except
  while the person types in a field. `lookAsk` is a pop-up on the pressed button: keep is filled green (Esc), the act is red words (Return, a fresh press only);
  a click outside keeps. One answer: a key pressed while the pop-up fades does nothing.
- **The question card**, while it holds the keyboard: 1 to 9 mark an answer, Return sends the marked or else the recommended one, O opens *Something else…*; a
  click answers at once. With nothing marked or recommended, Return does nothing.

**The window.** Settings ▸ General ▸ *New look* opens `NewLookWindow.swift`: one reused window, 900 × 700 at least, scaled, closed by both hide paths, with the
Flags window's key-monitor guard (which also covers its pop-up question, a child window). It takes no `DaemonClient` data and is **not** in `publishSeen()`, so
it never holds the live stream open. It opens dark when the Mac is dark or *Always dark* is on; Dark/Light, Glass/Solid and contrast last while it is open.
*Always dark* (`always_dark`, off by default, panel-only) is read by this window alone. The window's one held press is `LookPresses.shared`, flushed by both
hide paths and by Quit.

**Later steps** add the board tile (4), the agent tile (6), the message field (7) and light for the whole app (12). The sidebar and banners are built (*The
window's frame*).

## The Library

In full: `docs/library-and-autopilot.md`.

## The Autopilot page

In full: `docs/library-and-autopilot.md`.

## A fetched page loads and fails one way

A page that reads from the daemon holds one `Fetched<Value>` per subject and draws it through `FetchedPage` (`FetchedPage.swift`, the iPhone's rule and cases):
**loading** (`LookLoading`), **failed** (`LookFailed`, "… did not load", the daemon's words or "Dark Army did not answer.", **Try again**), **empty** (the
page's own `LookEmptyPage` with one verb) and **shown**. A later read that fails keeps what was on screen under one amber banner naming when it was read; while
the link is silent that banner is withheld, because the window's own says it. A search with no match is its own page, *Clear search*, never the empty one.

A page with columns uses `PageSplit` (`PageSplit.swift`): dragged dividers kept in `page_column_widths` as `<id>.sources` and `<id>.list`, a width out of range
reading as the default, and a reader that never goes under 300 points.