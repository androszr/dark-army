# Settings is a window with a sidebar, built from one descriptor tree

Part of the Mac window's contract (`docs/panel-window-contract.md`).

**Lead Agents' proposals** draw as `SettingProposalBar`, one strip above
the page whose row each concerns: the daemon's sentence verbatim, **Apply**
(which calls `SettingsActions.sendToggle`, the row's own call, only when
`SettingProposalRules.command` finds a live toggle row on the panel's own twin
of `setting_asks.PROPOSABLE`) and **Dismiss**. `SettingsLocator` finds a row's
page for the entry's press and for Lead Agents' open request, and
flattens the inventory `SettingsInventoryPublisher` posts: a projection of
`SettingsMenuModel.rows`, never a second inventory. `SettingsOpenWatcher`
records the first frame's serial and acts on nothing, and acts later only on
a higher serial stamped within 30 s.

`SettingsMenuModel.rows` is the only inventory; the ⋯ button, **Settings…**
and ⌘, open `SettingsWindowController` (`SettingsWindow.swift`; `show` never
re-presents it). `SettingsSearch.groups` heads each submenu and files loose
rows under `looseSection`'s headings (**Sessions**, **Board**, **This app** —
headings, never rows); `filter` matches every token against title, tooltip,
block and heading. The toggle overlay clears **only** on a `$context` publish.
A **key is never renamed** — `preferences.json` is written in keys, so a
rename reads as *absent* and silently resets that switch. `session_timeout`
lives in `preferences.DEFAULTS`.

**Where a row is drawn is `SettingsHomes.table`** (Foundation only): nine
sections, each with its headings and the row ids under them: **General**,
**Board**, **Accounts**, **Models**, **Projects**, **Devices**, **Security**,
**This Mac** (rebuild, the Chief Agent's rebuild switch, Restart, night
maintenance, Quit and *Stop everything…*) and **Advanced** (repairs, temporary folders,
Developer tools). It names places, never rows, has no fallback,
and `SettingsHomesTests` fails on an id of the old window (kept in
`SettingsRowsFixture`) with no home. A heading that is no longer drawn stays a
search word for the rows under it. **What the daemon is told is not what is
drawn**: `SettingsSections.wireMembers` sends the old section words
(`sessions`, `footer` included), because
`GUARDED_SETTING_SECTIONS` guards rows by them; an old word still lands
(`SettingsHomes.landing`; the pilots' lessons open on the Autopilot page).

**Every row shows its explanation.** One row shape (`SettingsRows.swift`):
the label, the tooltip drawn under it (the hover stays), the control on the
right (a switch, segments for a pick run of up to four, a pop-up above that,
one button in words), facts as words; a copyable value (a path, an id, a
version) is fixed-width. **`SettingsSections.dependents`** names the rows that
only matter while a master switch is on (*Dark Army may start sessions*, the
accounts switch, *Phone access*): drawn indented and dimmed on the master's
*drawn* (optimistic) state, and **never `.disabled`**, because the phone's two
switches are independent by design. A phone's away lengths stay `.custom` rows
ticked from `SettingsRow.checked`, never `.pick`, whose channel knows nothing
of `relay.json`.

**A press that cannot be taken back asks one question** (`SettingsAsk.swift`):
un-pair, end away access, un-enrol, install or stop updating an agent pack,
remove an account, hand off now, free temporary folders, restore settings,
copy the desk key, stop everything. Those rows are the red ones, except the
agent pack's one install row. Its kinds are tick boxes: a tick writes no file,
is sent nowhere, offers no Undo and is gone when the window closes; the
install row names the ticked mix and asks. There is one
open question (`SettingsWindowState.ask`); it closes unanswered on Escape, a
click outside, a change of section, page or search, the window closing, or a
change in what it names. A hand-off's `pressRow` opens it and only a second
press of the same row acts.

**A changed switch or choice is sent at once, then offers Undo** for five
seconds in this window (`SettingsUndo`, its own `LookPresses`; ⌘Z). Undo is a
second send of the old value; letting it run out, a second change or closing
the window keeps the new one. No offer for Devices and Security rows, a
proposal's Apply, a hand-off's press or a choice with nothing chosen before.

**Typed words go in a sheet** (`SettingsSheets.swift`): an account's name, a
deploy address, the relay, the router's model names and its client key. One card over the
dimmed page, inside the window's own view, never a system sheet, so nothing
holds up a quit (`SettingsWindowState.sheet`, one slot). The page under it
takes no press and no key; ⏎ acts, Escape and **Cancel** close, a click
outside does nothing. A refusal stands under its field and the words stay
until they change; closing forgets them, and gives the
keyboard back to the row that opened it (`SettingsSheetReturn`), the search
field only where that row is gone. A router key or model name the
menu bar would drop is refused in the sheet (`RouterWords`). The router key is
never given back to its field: the sheet says only whether one is stored. The account sheet
stays open and busy until the menu bar answers (the account is there, or
`account_error`), or says *Dark Army did not answer.* after a minute.

**This Mac** (`SettingsThisMacPage.swift`) opens on how Dark Army is: running,
its version, the processor's share and the power in the iPhone's words; a fact
nobody measured is left out. **Rebuild and restart** says how the running
build stands (`RebuildControl.state`, which the window's banner reads too) and
what the rebuild really does; after a failure the first line of the reason, **Try
again**, and *Show why* with the whole text. *Also on this Mac* holds two
doors, Magpie links (the Library) and Flags, with no row id and nothing on the
wire. **Accounts** (`SettingsAccountsPage.swift`) opens on a tile per account
with its two limits as rings, then *Which account* and a row per account.

**Models is a table**: `SettingsModelsTable` regroups the Agent models pick
runs into roles down and assistants across, one pop-up per cell, sending
only a changed choice; the assistants' columns share the card's whole width,
and an assistant with nothing for a role reads *Not offered*. Without a list
the page says so and offers **Restart**. The router's set-up words fold.
**Projects is one list, and each project a page**
(`SettingsProjectsPage`): **Enrol a folder…**, then the enrolled folders across
the page with name, folder, readiness and pack, and a ⋯ and right-click menu
(Knowledge, Hard Rules, Manual Checks, Show in Finder, Un-enrol…); a press opens
that project's page (`SettingsWindowState.page` = `submenu:project:<root>`,
keyed by the folder, never the label): readiness, agent pack, repository and
deploy, alerts and bug reports, knowledge, rules and checks, its own model table
(Inherit first), Un-enrol. The arrow or Escape goes back, and a project
un-enrolled while open goes back by itself (`reconcilePage`) and the list says so. No section draws
a short column beside a long one (`SettingsRenderTests`).
`SettingsModelsGridMetrics.minimumWidth` fits the
page at 820 and at 960, and cells anchor and flash, never a `GridRow`.

**Devices** (`SettingsDevicesPage.swift`) opens on **Pair a device…**, there only
while the phone door listens, then a card per phone: name, when it was seen and
how long it may reach this Mac; a press opens its choices, its *Connection
details* and Un-pair. *On this Wi-Fi* says under *Phone access* who can see the
door while it is open. *Away from home* folds, and opens itself when the link is
broken or a jump asks for a row in it (`SettingsDeviceRules.folds`). A refused
press stands at its row (`SettingsWindowState.refusals`). *Relay address…* and
*Live link address…* open one sheet (`RelaySheet.swift`): `set_relay`, then
`set_relay_ws`; the stored password is never given back, only whether there is one.
A save sends the words as they stood at the press, both calls, also when the
sheet has gone; a refusal it can no longer show stands under *Away from home*.
**The pairing window** (`PairingView.swift`, rules in `PairingRule`) stays open
to say how the code ended: paired, ran out or stopped. The code is dropped the
moment it ends, a new one comes only by a press, and *This phone can't scan*
asks for one that may be typed.

**Security** (`SettingsSecurityPage.swift`) is the open alerts, then every
refused try in a table (the newest 500), read on opening, on **Refresh** and
when the alerts change. **That was me** is held five seconds with Undo, then
sent; hiding the window sends it at once. The toast stands in the window that
has the keyboard (`LookPresses.toastHost`). The address a try came from is in
*Copy Row* alone. The Inbox's way in opens this page.

**Search spans every section.** `SettingsSearch.hits` runs the unchanged
`filter` page by page, and each hit carries a **crumb**: section, heading and
block joined with ▸ (*Board ▸ Starting*, *Projects ▸ proj*). The count line,
↑ ↓ and ⏎ work; nothing found offers **Clear search**. Pressing a hit opens
its section (and the project's page, and the Developer tools fold where the
row is in it), scrolls to the row and flashes it, an outline instead under Reduce
Motion; `jump(to:)` clears the mark after `markSeconds`.

**Proposals.** Needs you offers the same **Apply** and **Dismiss** on the entry
itself (`SettingProposalNeeds`): Apply reads the proposal again at the press,
stands only where a live switch is found, and its refusal stands on the entry. A card above the page says *Lead Agents propose* with the
daemon's sentence, **Dismiss** and **Apply** (⌘⏎), one at a time. A sidebar
row counts its section's proposals, and Security also its open alerts.

**Keys and the window.** ⌘1…⌘9 pick a section and ⌘F holds the search field,
through controls on this window only (never the main menu, which would make
them app-wide); ↑ / ↓ move the sidebar's selection once it holds the
keyboard; Escape closes the sheet, the question, then a page inside a section (a project,
the design system), then the search, then the window. The pop-up
counts as this window for the key monitor. The window is a
`LookWindowStyle` named `settings`: opens at **960 × 680**, floors at
**820 × 560**, a 236pt glass sidebar with the version at its foot; its frame
is kept by name under `window_frames` in `panel-position.json` and clamped on
screen on every show. The window is **unscaled**. While Dark Army is silent
the rows grey, except Restart, Quit, Rebuild and *Stop everything*, which go
by stdout. *Stop Everything…* in the app menu and More is a plain item, never
a `WindowCommand`: it opens Settings ▸ This Mac with the question showing and
never fires by itself.
