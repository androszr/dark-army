# Panel context — the Mac window, the rail, the inbox and the API layer

Relocated verbatim from `CLAUDE.md` on 20 Sep 2026 (`docs/ship-efficiency.md`
holds the paragraph map). This is the subject document for **everything the
Mac panel draws and how it reads the daemon**: the workspace pane and the
rail, the process table, the detail tabs and the hosted terminal, the inbox,
the window contract, the board's drawing, the card window and composer,
drafts, markdown, areas, chatter and the three rules of the API layer.
Loaded when the work touches `panel/` or `ios/` — and always on the
conservative fallback (`docs/agent-context.json`). The board's *rules* are in
`docs/context-board.md`.

Flags: `docs/feature-flags.md`. `FlagRules` (`FlagsModels.swift`) is
byte-pinned to `ios/BobPhone/FlagRules.swift` from `enum FlagRules {` down
and run on one table (`test_feature_flag_rules.py`); `RefusalRecovery` too
(`test_refusal_recovery.py`): edit both together.

## Panel (`panel/`)

A SwiftUI/AppKit executable (`BobPanel`). Takes the desk token off the menu
bar's context push (never from disk), GETs `/api/state`, holds `/api/events` (SSE) open, and renders the live buckets
with a per-agent face from `assets/cast`. Launched and driven over stdin by the
menu bar (`panel_process.py`), not respawned per click.

**The dashboard covers both halves** (`DashboardView.swift`,
`DashboardModels.swift`): the top bar's first segment, **dashboard**,
draws one page over the wide pane *and* the rail — `LivePulse`, machine
charts (`GET /api/vitals-history` every 15 s while shown), *what is using
this Mac* (`DashboardProcesses.swift`, `GET /api/processes` every 5 s while
shown: CPU, memory and GPU meters split Dark Army / other apps, then one row
per session, Dark Army itself and each app, sortable by each figure and
opening to its processes; the per-session resources box stands in until it
answers), tiles, Decide
now over the live fleet, limits, pipeline, jumps. **It follows the project
rail**, and its headline carries a picker (All, or one project) that
writes the rail it covers: Decide now, the fleet, the tiles, the pipeline
and the resources rows (`DashboardRules.scopedOwners`) keep the
rail's choice (`DashboardRules.inScope`), "N more waiting in other
projects" opens Inbox, the prompt reads `~/dashboard/<scope>`; machine,
limits, spend, Lead Agents and the pulse stay fleet-wide ("all
projects"). Waits, ages and "last change" ride `DashboardAgeClock` (each second while
an age is under a minute, then near each minute or hour edge) as leaf
`TimelineView`s gated on `client.visible`; stages and the session → card map
are cached per input (`DashboardCardCache`, `DashboardRedrawTests`). It decides nothing itself
(`DashboardRules`, `MachineChartRules`) and opens nothing its own way:
every press goes through `PanelView`'s navigation and leaves a ‹ at the
bar's leading edge back to it (`BrandBarRules.showsBackToDashboard`).
Wide pane and rail stay mounted beneath (opacity 0, no hits, no
VoiceOver). Long form: `docs/panel-window-contract.md`. With two Claude
accounts the limits box and the rail's band draw one run per account
(`UsageAccountRules`), each opening with its name, the hover naming its
email off the stdin context (`docs/transport-contract.md`, *Usage bars name
their account, never its email*).

**The workspace is a wide pane beside a rail, in one window** (`PanelView.body`):
a `BrandBar` in the window's hidden title row (`BrandBarRules`), then an `HStack` of the
project rail (`ProjectRail.swift`), a hairline, the wide pane taking every
point that is left, a hairline, and the fleet rail on the right (360–640pt,
⌥⌘0 hides it). The wide pane is `BoardView` **or the selected agent's
detail** (`AgentDetailPane`), decided by `RailLayout.leftPane(tab:selected:)`
— the detail only on the Agents tab with a row selected; Inbox always shows
the board. Three routes bring the board back, and all three
unselect the row (`deselect()`): a second click on the selected row
(`RailLayout.selectionAfterTap`), Escape (`TriageIntent.deselect`), and the
detail header's `‹ Board` button. `showCard(card:)` closes the detail so the
reveal has a board to land on; a banner tap keeps the selection and opens
the detail. The `card ⌗` chip opens the session's card in the card window (`board.openEditor`, as a board click does) and leaves the detail up
(Grok and Codex included). There is no reverse jump from an
editor any more: the extension and `reveal_panel` are gone.
**`showCard(card:)` sets `revealedForCard` after
`deselect()`**: on a hidden panel the reveal runs *before* the open's aim,
and `selectTopAttentionIfNeeded` reads the hold (never consumes it) so the
top waiter's detail is not drawn over the card just revealed. A changed row
list re-aims the selection only where it was *pruned*
(`RailLayout.reaimAfterListChange`), so a closed detail stays closed; a
deliberate open still aims at whoever needs you — on `FocusRouter.shown`,
bumped by the stdin `show`/`toggle` path when the panel was not on screen,
**never** on `client.visible`, which the occlusion callback also writes and
would reopen a closed detail on a window flip. That aim runs against the
snapshot frozen at the last `hide()` (which stops the SSE client), so the
`shown` handler also sets the one-shot `aimPendingSinceShown`, spent by the
first live snapshot through `RailLayout.aimAfterSnapshot(pending:selected:
revealedForCard:)` — aim only where nothing is selected and no card is held;
`deselect()`, a row click, `show(_:)` and a hidden panel cancel both flags.
**`BoardView` is never unmounted**: the `ZStack` keeps it under the detail at
opacity 0, hit-testing off and hidden from VoiceOver — **never `.disabled`**,
which propagates `isEnabled` into the plan-gate dialog and the drafts sheet
the board owns, and would leave one that is up modal with a greyed-out
Cancel — so its `@State` (the drafts sheet,
the row folds) survives every selection and its `.onChange(of: state.revealRequest)`
lands the reveal; opening the detail drops the board search field's caret
(`board.searchFocused = false`). The board is still not a mode, so its
shutdown is the panel's problem (`Lifecycle.swift`).

**Inside the rail, projects are tabs and the fleet is an htop table.**
`ProjectTabStrip` is the first grouping (`resolvedTab`, counts and the `!` state mark
per tab from `tabFlags`, `Other` last); under it `ProcessTableHeader` + one
`ProcessRow` per session. Columns: face / NAME / STATE / AGE / CMD / `⌗` `↗` /
CTX. AGE is compact (`12s` / `5m` / `1h`) from `started_at`, never
`duration_seconds`; an undated row shows a dash. The two chips are the
detail header's, reachable from the list: `⌗` reveals the session's card on
the board (absent where the session is bound to no card), `↗` raises its
terminal through `Triage.jump` (absent unless `isJumpable`); both slots are
reserved on every row and in the header (`test_process_row_chips.py`).
**Map view:** `docs/fleet-map-contract.md`. The message, the reply, the wrap-up and the
permission bar live in the `StdoutPane`, drawn by `AgentDetailPane` **in the
board's place** for the selected row only. The detail leads with `AgentDetailHeader` (`‹ Board`, face, name, `project ·
branch`, state, the `card ⌗` / `jump ↗` chips), which stays put on both
tabs. Under the header, on both tabs, `MessageQueueBand` draws the row's `message_queue` verbatim (`docs/steering-queue.md`). **A session Dark Army started says so on its own row.** `origin.py` stamps
`BOB_COMPANION_ORIGIN` into the terminal at the spawn, the hook carries it
beside the enrolment key, and the row publishes `origin_by` / `origin_card` /
The Accounts tiles under Settings ▸ Board ▸ Accounts and a row's
`handoff_line` are the daemon's words drawn verbatim
(`docs/launch-accounts.md`). `origin_line` — composed once by `origin.sentence()`, drawn **verbatim**,
**all three absent** where nobody stamped one. Four kinds (Start, Refine, a
consult, an ad-hoc terminal, naming none); the tombstone carries it too;
**Codex never carries one**, running no hook handler. An **attribution
boundary, not authentication**: a forged stamp grants nothing, a missing one
draws nothing (`docs/session-state-contract.md`, `docs/codex-contract.md`).
**Subagents are not drawn as rows**: both clients fold `_subagent_rows` into
`Agent.subagentSummary` and the helpers line. The Mac Fleet row's CMD column
leads with the newest live helper's role before the parent's task, so the
working stage is visible without opening the detail. A row carries the parent's
origin card as a **second** field (`card_title`, read as
`SubagentRow.qualified`), never folded into `label`, which keys
`liveStageNames`: folding it in stops a card highlighting its stage. **The detail has up to three tabs — Summary, Card where the session is on
a board card, Terminal where Dark Army hosts it — and a row with only
Summary draws no tab bar**: `DetailTab` (`DetailTab.swift`, copied
byte-equal into `ios/BobPhone/AgentDetailView.swift`) is five pure rules —
`defaultTab`, `tabs`, `showsTabBar`, `pane`, `terminalAttached` — that both surfaces
read and neither re-derives, tabled in `DetailTabTests.swift`. **Summary**
(the `details` case) is what a decision reads, most urgent first: a compact
header, the amber `NeedsYouBand` holding the asks (`StdoutPane` with its
message hidden) when the session waits on a person, `AgentProgressBand` (the
card's `run_estimate` ring and bar, the Now line, the journey rail), the last
message (`StdoutPane`, `messageHidden: false`, `barsAbove` when the band took
the asks), a vitals row (`AgentFacts.vitals`) and the card's footnote; it is
where a session with nothing remembered lands. **Card** holds the long
reading: `CardBriefBand`, the journey, every fact tile, the origin and area
lines and the collaboration map; each reopens on the tab and Terminal view it
was left on (`DetailMemory`, panel memory, pruned with the snapshot). **Terminal** is the live screen, `TerminalPane` filling what is
left, with permission, question, reply, wrap-up and low-priority bars kept
above it as a compact strip when they have something to show
(`StdoutPane.messageHidden`) — a permission ask must be answerable without
leaving the screen it is about. **Leaving the Terminal tab is the
disconnect**: not drawing the pane fires its `.onDisappear`, which cancels
the socket and sends `panel_terminal` empty, so `_panel_focused_sessions()`
empties and the pty's width goes to the phone; returning re-attaches and
every connection opens with `Screen.paint()`, so nothing is lost by
leaving. `alerts.py` re-arms this session's banners while Details shows,
because the screen is not on screen. ⌥⌘1 / ⌥⌘2 / ⌥⌘3 switch tabs
(`docs/panel-window-contract.md`).
**The pane is one socket, not
requests** (`terminal_stream.py`, `TerminalStream.swift`): `GET
/api/terminal/stream?session=` with the write token is answered `200` and
held open as a framed stream both ways — `D` bytes / `X` exit / `E` refusal
down, `I` keys / `S` size up, `kind + u32 length + payload`. The opening
paint is `Screen.paint()` — the emulator's own drawing, scrollback and DEC
modes included — **never the raw ring**, which starts mid-sequence — as
**one or more `D` frames** under `PAINT_CHUNK_BYTES` / the codec's
`max_plain`, so a picture past `MAX_FRAME_BYTES` arrives whole; a send
failing for anything but a hang-up logs and sends
`STREAM_SEND_FAILED_REFUSAL`, held by `TerminalNoteHold`. Keys go up in
order with no drain wait and **no permission-prompt refusal** (the dialog
is on this screen; the phone's line route keeps every refusal). SwiftTerm
is fed straight from the socket, never through `@State` (hidden, it buffers
in `HiddenTerminalBuffer`), and owns the pty size (`sizeChanged`, debounced; a repeated size is not sent). The look is VS
Code's Dark Modern (`TerminalLook`; *The hosted terminal wears the cyber cursor*,
`docs/panel-window-contract.md`). The emulator parses on *read*
(`Screen.defer`, `LAG_SYNC_BYTES`) — the loop's pty reader parses nothing
— and the broker carries bytes as `b64`, so the two counters agree across a split. **The phone draws the same emulator** (SwiftTerm in
`ios/BobPhone/TerminalPane.swift`): at home on the same stream, sealed
per frame on the phone door (`POST /api/terminal/stream`, `SealedCodec`,
a kind on `_home_open` and never an action); away fed by the sealed
`terminal` read's `since_bytes` leg — bounded by `TERMINAL_POLL_RAW_BYTES`
with `data_more`, the paint on `-1` or a fallen-off cursor too
(`_terminal_paint_tail` holds the rest), `grid=0` skipping the rows — and
typing raw `bytes` on `terminal_input`
under the desk's rules. **The width has one owner at a time**: the Mac
while the pane is showing the session (`_panel_focused_sessions()`, whose
one input is the pane's own `panel_terminal` heartbeat — it states the
session id only while the panel can be seen, so nothing is anded onto
it), the
phone once it is not (`terminal_phone_resize`, the hand-back
`_panel_pane_size`).
`terminal_stream_supported` on `_pipeline_writable()` is the marker; long
form `docs/transport-contract.md`, `docs/phone-contract.md`. Pinned by
`test_terminal_socket.py`,
`test_terminal_stream.py` and `test_phone_terminal.py`. The table is three
`processBand`s — Active, Recently finished, Abandoned — each a `PanelSection`
under the shared `SectionHeader` with its own count and fold, in a 7.5-row
viewport, absent rather than empty. **The viewport is measured, not
counted**: `processViewportHeight(count:measured:)` takes the band's own
`ListHeightKey` height (the same seam as `tableHeight`), so the row height is
the rows' business, and `processBandFits` switches scrolling off only when
the measured content fits — `PanelMetrics.processRow` (24pt) is the first
frame's estimate against a 26pt drawn row, and sizing from it cut the last
row mid-line. Pinned by `ProcessBandHeightTests.swift`.

**Order is `byStart` and status is not a term in it** (the daemon's
`started_at`; the panel oldest-first, the phone newest-first). A start time is
fixed for the life of a row, so the table only reorders when a session starts
or ends; an undated row sorts last, and the session id breaks ties.

**One state mark** (`AgentStateMark`, `StateMarkView`, byte-equal with the phone, `test_agent_state_mark.py`): `docs/panel-window-contract.md`, *One state mark*.

**"Needs you" is a property carried on the row, not a place above it.**
`attentionRows` — the `waiting` bucket plus any row carrying a notification
card or an open permission prompt — is ranked prompts → cards → plain waiting
→ held-by-dwell, and drives the BrandBar count, the tab's `!` mark and, on a row that is not `waiting` but holds an open ask,
the red edge on `ProcessRow` (STATE keeps telling the truth — `run` stays `run`
on a prompt-blocked row), and `selectTopAttentionIfNeeded` on open. It does
not *move* the row: a waiter is listed where it lives, once (`visibleRows`
walks one id per row). `attentionHold` delays *leaving* by `attentionDwell`
(5s), never arriving, because `needsHuman` **flaps** at turn cadence; the
dwell is stamped from each snapshot (`refreshAttentionHold`, driven by
`generatedAt`) as a **`Set` of ids, not a clock** — a `[String: Date]`
compares unequal on every snapshot — with times in `HoldStamps`, a reference
box `@State` cannot invalidate on. Nothing that needs a human is ever held
*back*.

**Everything waiting on a person is one list** (`Inbox.swift`, `InboxView.swift`).
The rail's tabs are **Inbox**, Agents, Map, **History**, **Reports** and **Autopilot**;
Inbox, Agents and Map are the strip (`Tab.primary`); Reports, Autopilot, History and Scouting
are segments of the top bar's view switch (`Tab.tucked`), a second press back to Inbox; ⌃Tab still walks all seven.
The panel has no Review or Worktrees page: a review run's Needs you entry
opens the run's own terminal row, and a card's folder and branch are read on
its card.
The view switch sits on the bar's left, right after the mask and before the
prompt: it decides what fills the window's left side. Comm is no tab — its door is
the **Lead Agents** tile at the foot of the project rail (below).
Empty states are one `Blankslate`; the bar's prompt is the bare path
`~/board/<scope>`; Increase Contrast swaps `line`/`muted` for
`control`/`text` (`docs/panel-window-contract.md`, *One empty state*). Inbox is the first case of `Tab` and the panel's default. The Reports
tab is the scout-report list in the board's place
(`RailLayout.LeftPane.reports`, `ScoutReportsPane`), the rail its search and
project rows (`ScoutReportsRail`), a text search merged in after a pause;
Escape closes an open report, then leaves
the tab (`closeReport`, `leaveReports`); `docs/sealed-reads-contract.md` holds
the two reads. The column opens with the shared `PageColumnHeader` (`# reports`,
freshness, Refresh, ‹ Board), then the `Search reports` line, a newest / oldest /
verdict switch (`ScoutReportSort`, `UserDefaults` `scoutReportsSort`) and the
project rows with their counts; each list row draws a confidence and a checked
badge where the daemon sent them (`ScoutReportBadges`, byte-pinned with the
phone); the reader's Card line opens the card window (`onOpenCard`) and each
Follow-up files a Prep card through `board_create`, the second press confirming
(`ScoutFollowUp`); the keyboard walk is `ScoutReportListNav` over
`ScoutReportsPane.shown`. History is the desk-only
wide page in the board's place (`RailLayout.LeftPane.history`), drawn the
whole width with no page column. It opens on **insights the daemon composes**
(`insights.py`; loopback `GET /api/history-insights`, `Insights.Report`): one
headline sentence naming where cards lose time, three figures with their change
against the previous range, a trend of waiting-for-you against agent-working
with release lines and shaded rule spans, cards finished per day, **What to do
next** (each line's one button: Review & merge all leaves History and arms the
Done heading's bulk button for the person's confirm, Lead Agents opens the
chat, the model router opens Settings → Board, *Show the cards* unfolds the
line's cards, each opening its card window), where an average card's time goes
and tokens per finished card (`HistoryInsightsViews.swift`; words drawn
verbatim, `Theme` colours only). Then the lower panels (By project, By model,
Helpers, Skills, Rhythm, Limits: `DeskBreakdowns`, folded by `HistoryDesk.prepare`)
and the acceptance and footnote lines. One filter bar: **7, 30 and 90 days**
(a held `today` or `all` reads as 30 days), project and the two assistants;
there is no person switch, no per-day card list and no per-card cost drill-in, and
Escape leaves History at once. Folds are cached on report and filters
(`HistoryFoldCache`), the page observes `HistoryFeed` and `HistoryPageState`
(the unfolded line, the once-per-visit count), never the client, and a held
report or insights answer shows while re-read (`historyHeld` / `insightsHeld`,
10 min; daemon 30 s); fetched on open and on a range or project change, not on
the SSE loop (`HistoryView`'s task runs `loadHistory` and `loadInsights`
together). `Insights` is byte-pinned with the phone's copy from `enum Insights {`
down (`test_insights_pin.py`; the models decode through `c.value` / `c.maybe`
only); events `history_viewed`, `history_range_changed`,
`history_finding_pressed`. `GET /api/lifecycle`
stays, undrawn. The phone's History is the week and its limit pressure, folded by
`LedgerWeek` and `LimitPressure`, byte-pinned (`test_ledger_week.py`,
`test_limit_pressure.py`); `CardActionWeight` too, on the phone's card screen (`test_phone_parity_verbs.py`); `BoardCardDelta` likewise (`test_board_card_delta.py`). `PrepareClock` (the setup step's running time), byte-pinned in `BoardModels.swift` / the phone's `Models.swift` (`test_prepare_clock.py`; `docs/card-worktrees.md`). The card window fetches one
session's record through `SessionRecord.swift`. Every rail section — Active, Recently
finished, Abandoned — folds through the one `SectionHeader`
(`RailWidgets.swift`; buckets and sections are `RailSections.swift`). The inbox is grouped under project
headings in `projectNameOrder` (`Other` last), a heading drawn **only where
there is more than one project**, and draws **three kinds, named by what
you do**, which are also their rank: `answer` (a permission ask or a
question), `look` (a card whose assistant has gone, or a hand-check
somebody asked for), `stopped` (an agent waiting on somebody).
`InboxWireKind` (ten names, `permission` to `decision`; a proposed Settings switch routes to Settings, whose strip is in `docs/panel-window-contract.md`, and `decision`, the last, is an Answer for a card parked on a one-way question that opens the card) is the name `inbox_ack` is keyed on and ranks inside a kind. **Nothing FYI is listed**: a ready plan
is the Backlog tab's, a closed card awaiting review the Done column's, a
burst of refused knocks the access-log window's. No tag, every edge red,
and the count is the length of the list on every surface.

**The Autopilot page** (13 Dec 2026, `plans/2026-12-13-autopilot-page.md`; its Trouble section carries one **Fix with an agent** button, `BoardClient.autopilotFix(goal:)` posting `autopilot_fix` with the goal's id and drawing the daemon's words, disabled in flight, counted as `autopilot_fix_pressed`) is a tucked page built the way Reports is: `RailLayout.LeftPane.autopilot`, `EscapeRung.leaveAutopilot` (`keys.autopilotOpen`), drawn as one column (`pageWithStrip`): the goals as a strip of choices across the top (`AutopilotRail`, scrolling sideways when they outgrow it) and the chosen goal's page below (`AutopilotPane`), both across the pane's full width — no side column and no capped centred column: header and progress bar, **Needs you** (each item a button that opens the card window; an old Done card the live board no longer carries is fetched whole first), **Cards** in filing order (headed **Route**, in route order with each step's next, after, held-by or replaced words, on a goal whose pilot filed a route) with chip, review verdict, door, risk and recap, **Trouble** and the **Charter**; a standing loop's page adds a **Readings** section (its number, limit, daily readings marked in line or over, open cards against the cap, the week's end) and the **Keep going for a week** button (`BoardClient.renewLoop(goal:)`, `board_loop_renew`, loopback only; `docs/standing-loops.md`). Every word is the daemon's (`GET /api/autopilot`, `autopilot_view.py`); the models (`AutopilotModels.swift`, copied to the phone) decode tolerantly and the only client-side rule is a chip's tone. The pane re-reads every 15 s while shown; `AutopilotPageState` is observed by the rail and pane alone.

**Which side decided each.** The daemon decides `endedWork` (`needs_you`) and
`manualCheck` (`manual_check_due`) — both need hook-stream freshness that is
not on the wire — and `Inbox.swift` **consumes them and re-derives neither**
(`test_inbox_surface.py`). The panel decides the rest: `permission` off the
prompt list, `question` off `Agent.questionList`, `waiting` off
`attentionRows` (the daemon's bucket plus the 5s anti-flap dwell). The
rule: **a judgment goes into the daemon exactly when it needs evidence the
panel does not have on the wire.** `needs_you` asks a second thing — that
the last state Dark Army saw *ended a turn* (`_mid_turn_quiet_ids()`,
`docs/session-state-contract.md`): silence inside one long tool call is a
working agent, not a lost session.

**A turn that ends on a work report is waiting on nobody, and the daemon
says so at the Stop** (`docs/session-state-contract.md`):
`session_stats.finished_quietly` reads the closing message — `## Work done`
with no `bob-tldr` / `bob-actions` — and the `add` path, **after** the
parking rungs and not as one of them, raises no card and writes `idle`
(`quiet=True`), so the row sleeps instead of asking. `StopFailure` and a
report with a summary are untouched. Claude only; `test_quiet_finish.py`.

A `tab_gone` row says "tab gone" and draws the same `# work done` block
(`WorkReport`, `test_work_report_parse.py`; *A Grok turn outlives its tab*).

**At most one item per row and one per card, and a card bound to a session
is one subject with it** (`Inbox.oneEntryPerSubject`, the phone's twin: after
the dismissals the top-ranked entry naming a session wins), and **no
kind-written sentence**: the word on the row (`InboxKind.word`) and the detail — the
ask, the question, the agent's `last_summary` or the tool it stopped on, a
card's summary or steps — say what this is. `Inbox.sentence(for:refusal:
queueReason:)` is **Dark Army's own words or nothing** (refusal, then queue
reason), drawn only where non-empty.

**The inbox routes; it does not answer, on both surfaces.** The whole row
is one press: a session entry calls `show(_ row:)`, a card entry
`showCard(card:)`; the phone opens the agent or card sheet. The Mac row
also draws that press as a `.primary` verb by kind (`InboxLayout.verb`). Every board
verb, the answer box and the Mac's permission verdict live on the destination;
only the phone's row answers a permission ask (`docs/phone-contract.md`). **One verb,
one meaning: Dismiss.** A row's Dismiss (a quiet × on the Mac, a swipe on
the phone) and the header's **Dismiss all** (armed then confirmed, disarmed by a changed list)
are `inbox_ack` — a daemon-shared hide until the subject changes; **a
session subject also drops its card and demotes `confused`/`error` to
`idle`** (`_settle_acknowledged_session`), so the strip, widget and row go
quiet too. `InboxWireKind.dismissable` is every kind but `permission`
(`inbox_ack.ACK_KINDS` / `NEVER_KINDS`, the same partition; a retired kind
is refused as unknown). Acknowledge, Clear all and the phone's
swipe-to-delete are gone; snooze stays absent. **Every entry draws the
agent's own face** (`inboxFace(for:)`; never a hashed stranger) and **how
long it has waited** from an absolute `since` stamped once in
`Inbox.items(now:)`; undated draws no clock. The phone's Needs you list (off its Dashboard tab) is
the same list as **compact rows** (`InboxRow`; a card entry is undated),
**Catch up across projects** sits on the Fleet tab
(`docs/phone-contract.md`), and its session entries come from the live
buckets alone (`PhoneInbox.liveBuckets`), the Mac's `Category.live`.

The phone restores the tab, Menu section, sheet trail and drafts after the
lock and a cold launch, and reopens each agent on the page it was last left on (`docs/phone-contract.md`,
*The phone comes back where you left it*). The phone's Comm tab, its shared
project choice and project screen: `docs/phone-contract.md`, *The Comm tab talks
to Lead Agents*, *One project choice across every tab*, *Siri asks Dark Army*.
An unchanged check-in redraws no phone tab (`docs/phone-contract.md`).

**The rail uses Signal** (`Theme.swift`, `docs/design-system.md`). Generated
semantic tokens from `design-system/tokens.json` supply graphite surfaces,
warm text, green actions, amber attention, one `needsYou` red for a waiting
person and pink `danger` for destruction; no raw system colour
(`test_no_raw_system_colours.py`). Type is six `Theme.Text` roles; prose
for sentences, mono for paths, commands, IDs, measures and terminal output.
Buttons are `AlarmOutline`'s four variants (`docs/design-system.md`,
*Roles every surface uses*). The dark appearance is asserted on both native clients.

The following paragraph records the previous appearance for migration audits;
it is superseded by Signal and is not the current visual contract.

**The rail is a CRT** (`Theme.swift`). Phosphor green on near-black, tokens
from `assets/proposals/board-look/03-fsociety.png`, monospace at every size
through `Theme.mono`. `preferredColorScheme(.dark)` and `.darkAqua` are
asserted, not inherited: a green CRT has no light variant.

**The panel is an ordinary macOS window, and it can leave**, stated
in full in `docs/panel-window-contract.md`; what must hold: `Lifecycle.swift`
enforces **exactly one panel, owned by someone** (an orphan with
`getppid() == 1` quits, a `--hidden` instance evicts `~/.dark-army/panel.pid`,
stdin EOF quits on a pipe or socket); `PanelExit` splits the departure because
`NSApplication.terminate` is a *request* an **attached sheet** refuses —
`requested` ends every sheet with `NSWindow.endSheet(_:)` first, `now` is the
watchdog's route and releases `PanelLock` by hand, and sheet-detaching is legal
**only** on a path ending in process death; the window is `.regular`, titled and
`.normal`-level, closing mirrors `hide()` and `windowDidChangeOcclusionState`
writes the same `visible`/`boardOpen` gate stdin does, both idempotent through
`didSet`, the covered edge after a grace; `Placement.swift` keeps **a frame per screen** and clamps on every
show; the Hard rules window (`HardRulesWindow.swift`, opened by Settings rows and `requestHardRules`) is one more auxiliary window, `docs/goal-readiness.md`; `SettingsMenuModel.rows` is the settings window's only inventory,
placed into nine sidebar sections by `SettingsSections` (Pilot lessons before **Advanced**; diagnostics under
**Advanced**; Restart, Quit and the kill switch in the sidebar footer) and a
preference **key is never renamed**; the keyboard is one `NSEvent` monitor
(`installKeyMonitor`) asking `KeyRouter.editing`, with Escape climbing
`RailLayout.escapeRung` and arm-then-confirm in `RowActions` — **a focused
hosted terminal owns every key**, guarded above every triage rung by
`keys.terminalFocused` *or* `TerminalFocus.holdsCaret` (the flag rides a
0.15s poll and cannot be the only test), with **one pure table deciding every
combination** and the monitor deriving nothing —
`TerminalKeys.verdict(keyCode:flags:characters:)`: `.type` bytes at the pty
(⌘⌫/⌘⌦/⌘←/⌘→/fn-⌫/⌘K, and ⇧⏎/⌥⏎ as **ESC CR**, since nothing on the pty
answers `CSI ? u` and kitty is never negotiated), `.app` (⌘C/⌘V/⌘A),
`.nobody` (⌘⌥O), `.triage` (⌥⌘1/⌥⌘2/⌥⌘3), `.swiftTerm` otherwise; **Option composes, it is
not Meta** (`optionAsMetaKey = false`, ⌥←/⌥→/⌥⌫/⌥⌦ restored by name, **no
preference key**); **a click claims the caret** (`PaneTerminalView`,
`TerminalKeys.claimsCaret`) and `DictationFocus.promote` refuses
(`mayPromote`) while a terminal holds it. The table and its ordering are
`docs/panel-window-contract.md`'s. `PanelMetrics`
sizes every band from constants and no `GeometryReader` may size the window
from the window; `PanelScale` / `ScaleHostView` is the one scaling seam; and
`.clickable()` (`Cursor.swift`) is a `.cursorUpdate` tracking area, never
`onHover`.

**A button only where the agent named a choice.** `<!-- bob-actions: Accept
| Iterate -->` beside the `bob-tldr` summary; `session_stats._parse_actions`
reads it (≤3 labels, ≤24 chars, deduped, stripped from the prose, cleared by
the next message that offers none); one button per label, sending it back
verbatim. No declaration means a field and a **Send** disabled while empty.

**And a way to finish reading.** `WrapUpBar` closes the terminal tab — its own
strip behind a hairline, **not a reply**, with **different reach** (reply
needs Dark Army's channel; this needs a terminal Dark Army hosts, or a Terminal.app window it opened).
Armed then confirmed. `close_session_terminal` calls
`session_io.close_terminal` and **then** drops the card and forgets the
row, never the other way round; it refuses while a permission prompt is up.
**A press here also finishes the session's board card** — the third door
into Done, above. The panel and the phone both send `by_person`, and **that
payload field alone is the guard, never the action name**: `close-out.sh`
posts the identical `close_terminal` action with no flag, and only when run
with `--close` on the person's request or with `--plan` from a card's
planning run, so an agent closing its own tab
finishes nothing; absent is
False, so an older build moves no card. Best-effort and silent — the tab is
already gone, so it never turns a landed close into a refusal. Reach is
published per row as **`can_close`** — distinct from `channel` and from
`can_type`, computed only for stopped rows — and the button is absent where
it is false; `can_type` still gates the `AskUserQuestion` option buttons and
nothing else. `board_close_terminal` is **on**; the `wrap_up` API action —
sent only by stale `close-out.sh` copies — refuses Grok before any close
(`GROK_WRAP_UP_REFUSAL`), and otherwise closes the terminal where
`board_close_terminal` is on and types `/clear` only on a non-prompt,
non-Codex-identity refusal (`wrap_up_or_close_session`); a prompt-blocked
session and a Codex identity mismatch are refused in
`close_session_terminal`'s words (`PROMPT_BLOCKED_REFUSAL`,
`CODEX_IDENTITY_REFUSAL`) and never cleared. Grok wrap-up types no
`/clear`. The Done leg never clears a conversation.

**And a way to carry on past a usage limit.** `low_priority_session` is
`wrap_up_session`'s sibling for one failure: a Claude session whose current
card is a `StopFailure` with `error_kind == "rate_limit"`. It types
`LOW_PRIORITY_COMMAND` (`/low-priority`) onto the input line through
`session_io.send_text` — a slash command, so never the channel — and only
once that has landed writes `state = "idle"` (re-stamping both event clocks)
and drops the card; `dismiss_notification` alone would leave `error`, which
`categorize` banks under `waiting`, so the row would stay in Needs you. Four
refusals, in order: `PROMPT_BLOCKED_REFUSAL`, `LOW_PRIORITY_NOT_CLAUDE_REFUSAL`
(an unstamped provider refuses too), `LOW_PRIORITY_NOT_LIMITED_REFUSAL`,
`LOW_PRIORITY_ALREADY_REFUSAL`. **`/low-priority` is a toggle**, so a landed
press is remembered in `_low_priority_sent` for
`LOW_PRIORITY_COOLDOWN_SECONDS` (600s, memory only, popped by
`_forget_session`) and both surfaces arm then confirm. Reach rides per row as
**`can_low_priority`** = `can_type` ∧ Claude ∧ not background ∧ no open
prompt ∧ rate-limit `StopFailure` card ∧ not within the cooldown — computed
beside `can_close` in `_enrich_agent_stubs`, `can_type` first so the one
shared `ps` is never asked twice. The panel draws `LowPriorityBar` above
`WrapUpBar` in the `StdoutPane`; the phone draws `lowPriorityBox`; both decode
the flag false by default and the card's `error_kind` as `""`. The action
`low_priority` is on `LAN_ACTIONS` and `REMOTE_ACTIONS` and deliberately not
in the phone's `settlingActions` — the row is not leaving. Its sibling
**Switch to local model** (`can_switch_local`, `switch_local_offer`,
`SwitchLocalBar`, `docs/local-model.md`, *Switching a limited session to the
local model*) sits right below it and is drawn from the daemon's words.

**Rebuild & restart is one press on the Mac**, unconfirmed: `RebuildButton`
and the agent's `RebuildBar` send `Panel.send(action: "rebuild")`; words via
`RebuildControl.title`.

**Asking for the board opens the workspace**: `installBoardObserver`'s
`.panelOpenBoard` notification calls `show`.

**A banner can aim the panel** (`FocusRouter`, `PanelView.show(_:)`). A
`show`/`toggle` on stdin may carry a `focus` session id; the view puts that row
in front (`applyFocus`): its project tab selected, the row selected, the
message unfolded. The request is **not consumed on read** — it carries a
sequence number and the view remembers the last one applied, since a tap
routinely beats the snapshot — and `focusedRow` exempts that row from
`selectTopAttentionIfNeeded` until the selection moves on its own.

**The board** (`BoardView.swift`, with `BoardState.swift`, `BoardLanes.swift`,
`BoardDrop.swift`, `BoardCardView.swift` and `BoardCardSheet.swift`) is four
stacked, foldable rows, **Prep → Backlog → In progress → Done**, each with
a caption shown only while it is empty, whose cards wrap as tiles (`GridItem(.adaptive)`,
`boardTileMin`..`boardColumn`) in **one vertical scroll**, drawn from
`DaemonClient.boardFeed`, not the client; no CRT overlay. Done starts
folded; flips from that default persist in `panel-position.json` as
`board_row_flips`. The rule is `BoardRowFold`, copied byte-equal into the
phone's `BoardView.swift` (`test_board_rows.py`); a search overrides a
fold, and a folded heading takes a drop. **The board never moves under the reader**: eager rows (`TileFlow`), no rebuild on a fold, the pressed heading anchors (`keepInPlace`), headings pin as an overlay. Epics: `BoardEpics`
(`docs/epics.md`). **Autopilot cards draw apart** (`BoardAutopilot`, Mac only): in every
row a goal card and the cards its pilot filed (`goal_id`) come first, one
tray per goal headed `Autopilot · <goal>` with the goal's stage bar, folding
per goal and row (`auto:<goal>:<row>` in `board_epic_folds`), no START, menu
or drop; the person's own cards follow under `Your cards`, or under their
epics where the row has any. The column, verbs and drops are unchanged. Prep has **Refine** (dispatches a planning session); the plan that session attaches moves the card to Backlog, and every newly written card lands there. **A card outlines one verb, chosen by its column** (`CardActionWeight`): Answer while a decision waits outside Done, else Refine in Prep, Start in Backlog, Done in In progress, Review & merge in Done where offered; every other verb is dim words, Start in a new tab included, and an absent primary promotes nothing — with one kind-aware exception: a scout in Prep outlines Start, because it has no plan to refine. Verbs, the confirmation rule, headings and the card window: `docs/panel-window-contract.md`, *Card verbs and one confirmation rule*.

**The board draws one line per card** (`BoardRowDensity`; the
phone's is `PhoneCardLine`, with no choice), in all four rows: importance, title, the summary's start, marks
(DECISION, MANUAL CHECK, REVIEW, then on a Done card DOCS / ORDINARY / SENSITIVE
(`change_risk`, a label only), NEEDS YOU, ENDED,
REFUSED, ATTENTION, STARTING, REFINING,
WORKING, AUTOPILOT, QUEUED, WAITS; phone: `docs/phone-contract.md`), area, project, assistant, the jump chip to its
session where one is jumpable, and the column's one
outlined verb (`CardActionWeight`, behind the tile's own gates and arms).
A click opens that card in place as the tile (`Face.opened`) across the
row's width, **one at a time**; a revealed card draws opened; a double
click still reaches the card window. A compact row has no `rowTileCap` and
no gap views — a release on a line lands before it. **One choice for the
whole board**, Settings ▸ Board ▸ Compact cards: `board_compact` (on, never
renamed, panel-only, off `PHONE_PREFERENCES`), carried to
`BoardState.compactCards` by `PanelView`.

**The phone's Prep row has a select mode too**: SELECT, a
tick on every card whose own screen offers Refine (`PhoneRowSelection`),
one armed-then-confirmed press sending
`board_refine_batch` through the press queue, drawn only where the board
says `refine_batch_supported`. In full, batch planning session too: `docs/phone-contract.md`.

**The phone's Backlog row selects too**: the same ticks,
judged by the Start rule, and one armed-then-confirmed press sending
`board_start_batch` synchronously, never queued, behind
`start_batch_supported`. In full in `docs/phone-contract.md`.

**The agent sheet swipes to the next agent in Needs you** and **The card sheet swipes to the next In progress card** (28 Sep 2026): `docs/phone-contract.md`.

**A Prep or Backlog card swipes on the phone too**, with the "2 of 5"
mark: `docs/phone-contract.md`.

**A held phone card opens the batch bar** (3 Oct 2026): a half-second hold on a Prep or Backlog card enters that row's select mode with the card ticked, and the verb, CANCEL and the assistant row sit in a bar above the tab bar; in full in `docs/phone-contract.md`.

**The Mac board's ticks outlive looking away too**: a
search, a project change or a fold keeps select mode and its ticks, the
batch button counts every ticked card drawn or not, and a tick never
moves a tile (`BoardTileFacts`, `BoardVisible.rowTileCap`).

**Each card shows who added it, and the board has a Filter beside its search** (13 Dec 2026): a badge on the line and tile, "Added by …" on the card window and `FILTER` with chips, on the Mac and the phone; `docs/card-sources.md`.

**Typing and dragging publish nothing on `BoardState`** (14 Nov 2026): `CardEditorState` and `BoardDragState` hold the draft and the hover (`BoardScrollRedrawTests`).

**The drop is the dispatch.** `.draggable(card.id)` on the card,
`.dropDestination` on the row, and `BoardView.drop(_:into:)` resolves
against the *current* snapshot: the payload is the **id**, not the card.
Releasing over In progress starts the assistant the card names; the daemon
moves the column, never this view. Three releases are no dispatch: **no
assistant named** refuses in words and does *not* move the card; **Dark Army's
launcher switched off** and **a card that already has a session** move it
plainly. A fourth is a dispatch *pending a word*: an **unplanned** card
dropped into In progress is **held** as `BoardState.pendingUnplanned` —
nothing is sent — and a `.confirmationDialog` names what is being skipped;
confirm replays with `skip_plan_gate`. The Start button's arm *is* that
confirmation on its route: the inline pair asks **"Start without a plan?"**.

The detail sheet gains a first-class **Plan** section when `plan_path` is set:
`PlanDiagram` (the plan's `- **Stages:**` header as tiles, its `## Files to
change` table as an iconed list; either half absent is omitted) above the
document rendered by `MarkdownText`, both read through `BoardDocuments`'
containment. A missing plan file is one orange line plus the path.

**A card leads with its summary.** `summary` is its own field end to end
(store column, API allow-list, channel tool argument), because every surface
must show it **without** the instructions; the prompt preview is the fallback.
The assistant is chosen **on the card** by the mark switcher
(`ProviderSwitch`: one focusable group, ← / → / Space / Return / Escape,
one VoiceOver group named Assistant), gone once a session is bound; no
surface draws an assistant menu. `ProviderChoice` is the shared rule,
byte-pinned to the phone (`test_provider_switcher.py`); the key monitor
stands aside on `KeyRouter.controlFocused` (never `keys.editing`).

**Clearing Done is a bulk destruction, so it is confirmed against an exact
set.** `BoardStore.clear_done(expected_count, expected_token)` is one `BEGIN
IMMEDIATE` transaction: it re-reads the store-wide Done scope under the same
lock as the category-scoped `DELETE` and refuses unless **both** the count and
the membership token match. The token is `_done_scope_token` — SHA-256 over
the Done ids, each prefixed with its byte length — and rides the board
snapshot as `done_clear_token` beside `counts["done"]`, from **one** store
read. `api_server` validates the digest's shape (64 lowercase hex) before the
daemon sees it. Panel side: `BulkClearDoneTests.swift`. The phone is a second
surface of the same `board_clear_done` / count+token pair, armed once then
confirmed (not the panel's two confirmations), drawn absent against a Mac that
does not publish `clear_done_writable`.

**Prepare writes a card's fields from plain words** (`card_prepare.py`),
`session_title.py`'s pattern with two departures: its **cwd is an empty folder
under the state directory**, never the project, and it has **two modes on one field**. The
composers open in two phases (`ComposerPhase`, banked as `expanded` on the
draft): idea, Prepare, assistant and attachments first; the rest after
Prepare answers or the person presses fill in myself. Without `idea` — the legacy press, byte-identical argv — it writes
`prompt` and `workflow` only and never rewrites the person's title and
description. With `idea` — the composers' one box — it drafts seven answers: `title`,
`summary`, `prompt` and `workflow` (`MODE_HEAD_IDEA`, `parse_idea`,
`title_refusal` / `summary_refusal`, which **reject rather than truncate**)
plus the card's objective — `beneficiary`, `intended_benefit`,
`success_criterion` (`OBJECTIVE_LABELS`, `parse_objective`,
`objective_refusal`: over `board_outcomes.OBJECTIVE_LIMITS` refuses the
press, empty and `NONE` are no suggestion). **A suggestion lands only in an
empty box** on both composers — title and summary are overwritten because
idea mode asked for them; the objective is the person's whenever typed. The
three boxes sit under Instructions on both composers before the first save,
bank with the draft, ride `board_create` only when non-empty, and the phone
draws them only where `objective_on_create_supported` rides
`_pipeline_writable()` (an older Mac 403s the whole sealed create).
Neither mode saves anything; the answer lands in the composer as editable
text. The two heads and two parsers are separate, so a legacy answer echoing
`SUMMARY:` cannot change legacy parsing. Compatibility, on both clients: the
idea rides in `summary` too when nothing was typed there, the daemon prefers
`idea`, and a returned `title`/`summary` is applied **only when non-empty**.
`idea` is composer scratch — no card, no store column, no snapshot; only
`card-drafts.json` and the phone's draft slot. **The helper is the card's own
assistant, on that assistant's cheap model** (`card_prepare.HELPER_MODELS`,
`helper_tool`): `codex exec` on `gpt-6-luna`, `grok -p` on `grok-4.5`,
and claude — or a name Dark Army cannot run headless — `claude -p` on Haiku with
its five flags (no transcript, no hooks, no MCP servers, `--model haiku`, `--tools ""`).
The brief is the named agent `bc-card-preparer` — a project copy wins, then
a user copy, then the shipped `card_preparer_brief.BRIEF`; a copy that no
longer asks for the labelled answer is set aside for the bundled one. Claude
is started *as* that agent (`--agents` / `--agent`); grok by `--agent` on a
file Dark Army writes under the state directory; Codex, which has no such switch,
gets the brief at the top of the prompt. The data half (which labels to fill,
the roster, the fields) still rides the prompt, never `--system-prompt`. The
roster excludes the preparer, so a card never lists it as a stage. Codex gets
`--ephemeral`, `--ignore-user-config` and a `read-only` sandbox, grok
`--no-subagents`, `--disable-web-search`, `--no-plan`. Neither of those two
can switch Dark Army's hooks off, so `card_prepare.env_for` points
both hook addresses at `QUIET_HOOK_*` and the helper is never a row. The
executable is `dispatch.resolve_executable(helper)`. With attachments, Claude
reads them (`--tools Read`) under a per-file `--allowed-tools` grant and is told **not** to
list their paths; codex and grok have no per-file grant, so Prepare refuses those two in words.
`_prepare_card_text_locked` strips link-only lines with
`attachments.strip_path_lines` *before* `card_prepare.refusal` judges the
text; the list is handed to the assistant once, at start —
`_dispatch_card_locked` and `_refine_card_locked` both append the block, and
Start strips first. Prepare is always offered; `prepare_enabled` stays in the
snapshot for the phone.

**Prepare also offers an opinion about *which project* the card belongs
to** (the `FOLDER:` label names a project root). The prompt gains a
`FOLDER:` section before `AREA:`, so their trailing text lands inside
`SPECIALISTS` where `_clean_specialists` already drops it, and neither
`_SECTION` nor `_SECTION_IDEA` is widened. The closed set it may name is the
board snapshot's `projects` **∩** `_known_project_roots()` — a root with a
live session but no open window is unselectable in either picker.
`card_prepare.parse_folder` returns a member of that list or `""` — never the
model's own string — computed *after* `refusal`, so an off-list, invented or
`NONE` answer is **no suggestion**, never a refusal. It rides the reply as
`suggested_root` beside `title` / `summary` (absent means no opinion), and both
composers **apply it on arrival** through the picker's own path
(`selectProject` behind `projectBinding` on the panel, `projectRoot` on the
phone) when it names a listed project that differs from the current one
(`ProjectSuggestion.decide` on the panel; the phone inlines the same rule).
A picker move clears the composer's `workflow`. The root the picker held goes
into `revertRoot`, drawn as `Dark Army picked <X>` plus one button `Use <Y>
instead`, absent when the previous value was empty or unlisted; the button or
a touch on the picker clears both slots. The line is gated on `revertRoot`,
never on `offer`. Both are view state on both surfaces: no card, store
column, snapshot or banked draft. With fewer than two offerable roots the
folder block is empty; the area section remains present.

**`BoardCardSheet` is one surface for reading and editing, and a window, not
a sheet** (`CardWindow.swift`; the old type name stays).
`CardWindowController` owns **one** reused `NSWindow` (titled, closable,
resizable, `.normal`, `.darkAqua` asserted) following the single
`BoardState.editing` slot: another card swaps that window's content, never a
second window or draft. `BoardState` is injected `@ObservedObject`,
constructed exactly once. `hide()` and the panel's `windowWillClose` close it
through `closeEditor()` + `forceClose()`, in that order; `show()` re-presents
whatever `editing` still names; every close route lands in `closeEditor()`,
and `windowShouldClose` is the `composerSaving` refusal. Two costs: the key
monitor has a card-window guard beside the sheet guard (`owns()` narrow,
`isKey` total, **below** the sheet test), and the SSE `visible`/`boardOpen`
gate is the union of the two windows' occlusion. **`Notification` must be
written `System.Notification`** in that delegate — this module has its own
`Notification` model, so a callback declared against it compiles, warns and
is never called. **A saved card's sections follow `CardSections`** (Foundation
only; `stage` over `column`, `link_state`, `manual_check_due`, `run_active`
(bound, not running: `ended`), never the tool): **five tabs** —
Summary, Work, Plan, Messages, Edit (`CardSections.tabs(for:)`,
`tab(for:)`; the timeline is part of Work) — in a bar **fixed under the
header, never in the scroll**; Summary opens with the name, the assistant
row and `summaryHead` (status, the message box, queued) in a raised panel,
and a tab change starts at the top (`.id(shownTab)`); no chevrons. A tab with nothing to show is
not drawn; the picked tab is `@State` cleared on card swap and stage change;
the header is the column chip, the one verb and `⋯`, each `fixedSize`; the lead's assistant row writes at once, like the
tile's; `closeEditor()` disarms. Phone copy byte-equal
(`test_card_sections.py`). **A scout's report is its own `REPORT` section**
(`reportSection`; `docs/context-board.md`). A card flagged with a check file
draws the file in its manual-check section with **Passed** / **Failed** and
**Open in Checks** (the Checks window, `ManualChecksWindow.swift`, from
Settings → Projects), where Mark checked is hidden.
**Done-card review and merge**: `CardMerge.swift` (pinned with the phone's),
`docs/card-worktrees.md`.

`refiningLine`: the card window's refining line.

The composer is the same view with `card == nil`, plus three things a card
could never show. **The documents the card points at**: `BoardDocuments` pulls
path-shaped tokens out of the prompt and resolves each **inside the card's
own project root**, standardized, so neither an absolute path nor `../`
escapes; the panel reads the file itself. **The session doing the card**, with
a message box riding the panel's `reply` route (`kind="user"`), drawn only
where `channel` is true. And **deletion**, armed then confirmed; `BoardState`
keeps `armed` and `deleteArmed` as **separate** slots.

**A half-typed composer survives its own close** (`Drafts.swift`,
`DraftsSheet.swift`). `BoardState.bankComposerDraft()` writes a row to
`card-drafts.json` and releases the staging folder *without* removing it;
autosave every `CardDrafts.autosaveInterval` (10s) covers `PanelExit`'s `now`
route. An empty composer discards (`worthKeeping`: any typed field, or a staged
file). A successful create removes the row **before** `keepStagedAttachments()`
clears `stagingId`. A `DRAFTS (n)` button sits beside + NEW CARD, absent at
zero. **The store is panel-local and the daemon never reads, serves or
snapshots it** — its entire involvement is `card-drafts.json` in
`paths._PRIVATE_FILES`.

**A `.md` file is drawn as a document, not as its bytes** (`Markdown.swift`).
`AttributedString(markdown:)` handles inline text; the local parser handles
blocks line by line. `http`/`https` links, written or bare, are live and
open in the default browser; any other scheme becomes its label; only `.md` is rendered; list-item
hanging indents fold into the item; a single newline is not a line break.
`Markdown.tableAlignments` obeys a table's `:--` marks, else trails all-figure columns, in a
`MarkdownTableLayout`; code spans are tinted. The phone copy from `enum Markdown {` down is
byte-pinned by `test_phone_theme_drift.py`: edit both copies together. Memoised. Fences named `chart` / `compare` / `checklist` draw natively through `MarkdownBlocks` (byte-pinned, `test_markdown_blocks.py`), else as code; grammar in `docs/agent-pack.md`, *Native blocks*.

**An agent banner is a monitor, and a burst of them is one row** (the
control room, `AgentBanner` / `MarkdownPiece` / `AgentBannerWall` in the same
pinned region). A code block holding `[_][=][X]` and a `.---` edge is read
off its ASCII (role, agent, phase, title, tagline, caption) and drawn as a
small monitor in its role's tint; adjacent banners share one reflowing row.
The source is never edited: opening a monitor shows the verbatim text with
its copy. `\.agentBannerHelpers` carries the session's running helper types:
nil draws lit and still, a list matches exactly (`agent`, role slug or
`bc-` + slug) to `running` (sweeping bar, caret, slide-in once, under a
`TimelineView` paused otherwise) or `done` (dimmed). Every state is the same
size, so `measuredOnce` stays honest. The Mac chat sets the list on bubbles
after the person's last message only, `[]` before; the phone sets none yet.
Opening counts `comm_banner_opened`.

**A card can name its area** (`Areas.swift`, byte-equal on Mac and phone).
`AreaGrid` offers eight reflowing tiles with the usual lead's portrait and
name, drawn only when `areas_supported` is true. `area` defaults to empty in
every decoder and rides the revision-guarded writes and queued phone creates.
Prepare's `AREA:` and `DEPENDS ON:` answers are closed-list suggestions,
applied only into an empty box (`docs/card-dependencies.md`); the daemon
answers `universal` where the helper named none, and idea-mode and area
labels tolerate markdown decoration while legacy `_SECTION` does not. A plan's
`- **Area:**` header seeds an empty field on attachment and launch through
`fill_area_if_empty`; a later launch can re-seed a person's cleared field.
**The objective takes the same route**: the plan's `Who benefits:` /
`Intended benefit:` / `Success criterion:` headers (`read_plan_objective`)
land via `fill_objective_if_empty` — empty boxes only, clamped, stepping
`outcome_revision` — at attach and the launch backfill; `dark_army_add_card` names
no objective field.
Start appends its area and usual lead after the objective block, asking for
`.claude/leads/<slug>.md` only when that managed brief exists.

`Specialists.swift` keeps seven stage descriptions, byte-pinned below its
marker by `test_phone_theme_drift.py`. A known stage draws a short marker;
an unknown name keeps its djb2 face. The crew band shows one area
lead and keeps recorded legacy faces and the existing step-counter arithmetic.
`workflow` still rides the card end to end. An undeclared helper is refused
on a changed saved-card editor value and dropped on create (`_roster_verdict`),
where the composer has no typed specialists box to repair. The phone's
`Cast.swift` remains a partial copy: the names, art-only face, portrait lookup
from `Bundle.main`, agent hash and `character(forNickname:)` (pinned by
`test_goal_thread_phone.py`). `CastQuotes` is byte-pinned from `enum
CastQuotes {` down (`test_cast_quotes.py`). Neither portrait copy animates.

**Dark Army talks while it waits; nothing spins** (`AgentChatter.swift`, the
fourth marker-pinned pair). In full in `docs/agent-chatter.md`; what must
hold: the lines ship in code, the reveal is a pure function of `now - began`
under a `TimelineView`, a caption is never replaced (only the spinner), and
`ProgressView` stays at **zero** across both clients (a loading sentence
wears `LoadingLine`'s caret).

**Review runs** (`snapshot.review`, `ReviewRules`): no page draws them; a run
waiting on picks is one Needs you entry that opens the run's terminal row
(`docs/review-runs.md`).

**The Terminals view and Lead Agents' tabs**: `docs/panel-window-contract.md`,
*The Terminals view*.

**Comm talks to Lead Agents** (`CommRail.swift`, `CommRules.swift`),
inside the **Terminals view**, opened from the **Lead Agents** tile at
the foot of the project rail (`ProjectRailRules.missionPress`; a second press
closes the view, any project choice on the rail leaves it). It is no project
tab: with `TerminalsPane.missionShown` the strip reads LEAD AGENTS, draws
no project tabs and no git switch, and the pane draws `MissionTerminalColumn`
alone, full width. The + may ask Claude or Local, and a local tab wears LOCAL
(`docs/local-model.md`, *Lead Agents on the local model*). The project tabs list only the rail's chosen projects
(`ProjectRailRules.terminalsInScope`, `gitRootsInScope`). `CommRail` (drawn nowhere since 30 Nov) was the status line, the four quick-question chips, a
`TextEditor` composer with the card composer's `DictateButton` gate, Send
(`client.terminalInput(session:text:)`, the text route), Open where it is
off or ended, and an armed-then-confirmed End (`missionOpen` /
`missionEnd` on `BoardClient`, `X-Bob-Token` through `post`). The column is
a second `TerminalPane` for the mission session drawn **only** there —
`AgentDetailPane` only on Agents — so one pane states `panel_terminal` for
that session at a time and the pty's width keeps one owner. **Or a chat**
(5 Dec 2026, `MissionChatPane.swift`; `CommChat.swift` byte-equal with the
phone's, `test_comm_chat.py`): Settings ▸ Hosted terminal ▸ *Terminals
as a chat*, `comm_chat`, on by default, panel-only (the `cyber_cursor`
shape), for Lead Agents and every agent's Terminal tab. The window's
chrome is Liquid Glass (`Glass.swift`), switched back to the opaque look by
`classic_look` (off by default, panel-only, the same shape; Settings ▸
General ▸ *Classic look*; `panel-window-contract.md`, *Classic look*). The terminal
runs underneath; the chat reads the journal (`GET /api/conversation`) about
every second while `running`, a send waits or **within 30 s of a send or the
tab's focus** (`CommChat.followPause`'s `sinceActive`, held in `CommPace`),
else every four, only while shown, and sends on `terminal_input`. A dialog is answered in the chat by
`StdoutPane`'s bars (`messageHidden`); a *raw terminal* / *chat* button
flips the view (an agent's, per session), never the setting. The field is the
cyber composer (`CyberField.swift` byte-equal, `test_cyber_field.py`). Source of truth is
`snapshot.mission` (`MissionSection`, `TerminalModels.swift`; absent carries,
present-but-undecodable throws, `Snapshot.Section.mission`)
and `snapshot.agents.row(session:)`; `Agent.stub(sessionId:)` is what the
pane is handed before the row lands. `CommRules` — the chips, `line(from:)`,
`status(...)`, `canAsk`, `showsEnd`, `showsOpen` — is Foundation-only and
byte-pinned to `ios/BobPhone/CommRules.swift` from `enum CommRules {` down
(`test_comm_rules.py`, which also runs it under `swiftc`). Escape on Comm
is `RailLayout.escapeRung` after the composer's own claim on it (*The composer keeps up with the terminal*); the arrows walk no rows there.
Hold to talk from any app: `docs/comm-composer.md`.

Three rules in the API layer (`Models.swift` — envelope and fleet — with
`BoardModels`, `EnrollmentModels`, `TerminalModels`, `ActionModels`;
`DaemonClient.swift` with its `BoardClient` / `Fetchers` / `OutcomeClient`
extensions): Swift's synthesized `Decodable` **throws on a missing key** even
when the property has a default, so every model decodes through tolerant
helpers — one absent field must never blank the panel. Writes need the
**`X-Bob-Token`** header, not `Authorization: Bearer`; reads are ungated, so
the wrong header looks like it works and every action silently 403s. And
**the panel decodes no version markers**: the `*_supported` /
`*_writable` flags are for the phone, which can meet an older Mac; the panel
ships with its daemon, so `Board` carries none and every "drawn absent on an
older Mac" sentence below is the phone's.

**The header carries the desk token, and it never comes from disk.** It
arrives on the menu bar's `context` push over stdin (`PanelContext.deskToken`,
empty until the first push, never blanked by a push without one); the file
under `~/.dark-army` is the session token, which only closes terminals and
reads. The launch push usually beats the token's minting, so the daemon
calls `on_desk_token_ready` the moment `ApiServer.start()` returns and the
app pushes again (never respawning). A 403 sends `context_refresh`, at most
once a second, and the app pushes the context again (`docs/transport-contract.md`, *The loopback door
has two tokens*). Settings → Advanced → **Copy desk key** (armed, then
confirmed, drawn only while a key is held) puts it on the clipboard for the
person's own tools.

### The chat composer's Stop, counter and cap (13 Dec 2026)

While a chat's session runs and the field is empty, the send circle is an
amber-outlined stop square (Esc on the Mac) that sends `CommRules.stopKey`
over the raw `terminal_input` route; typing turns it back into send. It is
there on every chat, agent Terminal-tab chats (`chips: false`) included. Past
80% of `CommRules.maxChars` the composer shows "n / 2,000" (mono 9, amber at
the cap); a message over the cap is **refused in words**
(`CommRules.overCapLine`), never clamped. `CommRules.unclamped` / `length` /
`counter` / `charsBucket` are byte-pinned with the phone. Events:
`comm_message_sent`, `comm_stop_pressed` (`panel_analytics.PANEL_EVENTS`;
the phone's are counted at the sealed door, `_track_phone_comm`). Tool steps
stay out of the chat (`CommChat.chatBubbles`).

## Card window: Plan, Messages and Work tabs

The Plan tab draws the plan's markdown straight into the tab's own scroll:
no inner `ScrollView`, no fixed height, no box. Messages draw each message as
a quiet card (header: who, asked or replied, time; body: `CardText.parts`
label/value rows plus the shared `MarkdownText`; a question stays plain
text). A goal's thread post (`via == "goal_thread"`, `kind != "note"`) draws
its author face (`AvatarView`, `Cast.character(forNickname:)`), the name, the
word "posted", the time, the text and the daemon's `delivery` words verbatim
(`goalPostRow`, which asks `GoalThreadRule` what is a post and what name to show); `CardMessage.delivery` decodes with `c.value`, `""` on an
older daemon. The Work tab runs the daemon's report through `CardText.separated`
so each `**Label:**` line is its own block, and lists changed files with the
whole path wrapped and the counts in one right-aligned column.
`CardText` (`CardText.swift`, `CardTextTests.swift`) is a pure helper before
`Markdown`, not a change to it; the phone copy is `PhoneCardText` in
`ios/BobPhone/WorkRecordView.swift` (the phone draws a goal card's thread through the pinned `GoalThreadRule`,
`test_goal_thread_phone.py`, `docs/phone-contract.md`, *A goal's thread is
drawn on the card screen*; its plan already flows in the screen's scroll).
Both copies move together.

### The chat is fast and honest (13 Dec 2026)

**No veil.** The pane remounts per session (`.id(activeSession)`); a
conversation already in `CommChatFeed`'s per-session memory is drawn at once
at its newest message. A cold read is one centred row 20 px from the top, a
breathing green caret and "loading the conversation…" (mono 11, muted), and
the bubbles appear in place, unfaded. The matrix-rain veil (`CommChatVeil`,
its 0.35 s settle and 0.22 s fade) is gone; the rain remains behind the empty
welcome only.

**A reply arrives whole.** No typed reveal: the finished markdown fades in
over `CommChat.fadeIn` (150 ms, `CommArrival`), selectable from the first
frame; the newest reply that arrived while the chat was open (`CommChat.edged`)
carries a 2 px `CommChatLook.cyber` left edge for 2 s that then fades over
0.5 s (`CommChat.edgeOpacity`, a pure function of the arrival time). Reduced
motion cuts instead of fading. `CommChat.swift` stays byte-equal with the
phone's (`test_comm_chat.py`).

**The connection strip.** Two reads of `/api/conversation` in a row that fail
(`CommChat.missesBeforeLost`) set `CommChatLog.linkDown` and lift the loading
row; `CommLinkStrip` draws between the tab strip and the conversation a 26 px
strip, amber at 8% with a 1 px amber 50% bottom border: "● Dark Army is not
answering · last update HH:mm" (mono 10) and an outlined **Retry** (re-pulls).
The next good read turns it mint for 1 s reading "back", then collapses. While
it shows the composer's placeholder reads "Dark Army is not answering" —
a sentence only (nothing queues): a send still goes out at once and is
refused in words if the Mac does not take it. Event `comm_link_lost_shown {surface}`
(`panel_analytics.PANEL_EVENTS`, `analytics/events.md`).

### Where the chat stands, at a glance (19 Dec 2026)

One phase, the same words on the Mac and the phone (`CommChat.phase`, in the
byte-equal `CommChat.swift`): **WORKING**, **NEEDS YOU** (a permission or a
question waits, outranking work), **YOUR TURN**, **ENDED**, and **STARTING**
before a new session has its id. Colours: working `CommChatLook.cyber`, needs
you `Theme.needsYou`, your turn `CommChatLook.turn` (#7cb4ff, apart from the
green in hue and lightness), ended `Theme.faint` with a hollow dot.

- **The pill.** On the Mac, `CommPhaseBar` tops every chat pane (Comm and an
  agent's Terminal tab): dot, word and a detail — the step count while
  working, "permission" or "question" while waiting, "finished HH:mm" on
  your turn. Under it 2 px: a painted sweep while working (static under
  Reduce Motion or a hidden panel), solid alarm colour while waiting, the
  hairline otherwise. On the phone the header's dot and word became
  `CommPhonePhasePill`, the line under it `CommPhoneSweep`, and the pager's
  tab dots take the phase colour.
- **The working line names the step** (`CommChat.liveStep`): the newest tool
  call since the person's last words ("Read · CommChat.swift", cut at 64),
  then "step N · 1m 42s" counted from the person's message. On the Mac
  `CommWorkingRow` keeps its verb only before the first call and paints the
  clock alone; the phone draws `ChatWorkingLine` while the row runs.
- **A receipt ends each exchange** (`CommChat.receipts`): "✓ Finished 14:32 ·
  3m 05s · 12 steps" under the exchange's last reply, in the turn blue; the
  newest exchange has none while the agent runs. The Mac caches receipts and
  the live step in `CommChatFeed` beside the bubbles.
- **The composer says what typing does** (`CommChat.phaseHint`): "Working —
  a message now waits in line", "Answer above, or type to …", "Your turn —
  message …".

### The composer keeps up with the terminal (13 Dec 2026)

Focus on mount, Escape reaching the composer before `RailLayout.escapeRung`,
↑ recall, the "…" menu once a chat has words, `/` and `@` completion and the
picture tiles: `docs/comm-composer.md`. Event `comm_completion_used {kind}`.
Copy (the run's hover row, a code block's 22 pt header), earlier messages
loading at the top, day dividers: *Reading and history* there; event
`comm_copy_pressed {surface, what}`.
