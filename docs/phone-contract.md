# Phone contract

This is how the phone app (`ios/BobPhone`) behaves on its own screen and on its own clock: what it draws, how it wraps, how often it checks in and which way it goes. `CLAUDE.md` restates the invariants and points here; this document is the text they were lifted from. The wire itself — the sealed doors, the reads and the relay — is `docs/transport-contract.md`.

## The phone does not clip prose

**The phone does not clip prose.** Every surviving `.lineLimit(` there is
a fixed-width column, a horizontally scrolling strip, a reserved-height
chrome line or a `5...` **minimum**; everything else wraps and the screen
scrolls, and a cap removed from an `HStack` child carries
`.fixedSize(horizontal: false, vertical: true)` or it is a no-op. A
preformatted terminal or code block is the scrolling-strip case: it takes
`.fixedSize(horizontal: true, vertical: true)` inside its own horizontal
scroll so the drawing does not wrap to the pane — `Markdown.swift` is the
one file that may say `horizontal: true`. A `.navigationTitle` is **always
a literal** — UIKit ellipsises an inline bar
title and no modifier makes it wrap — so the long thing is drawn in the
body instead. Pinned by `host/tests/test_phone_text_in_full.py`.

**And it keeps its own link timing.** Every completed request on either
route is one `LinkTimingSample` (`ios/BobPhone/LinkTiming.swift`): when,
`home` or `away`, the kind, the Mac's inner status, the post leg, the
whole trip and the Mac's own legs off the reply envelope's `timing` (0
where an older Mac sent none). `LinkTimingStore` keeps the newest 500
under `Application Support/link-timing.json` with `HeldPictureStore`'s
discipline (writes floored at 15 s and serialised, cancellation checked on
both sides of the file; `adopt` drops another Mac's ring), survives
`stop()` and is dropped by `forgetPairing`; the file holds route words,
kind words, statuses and seconds, **stamped with the pairing-generation
token as the held picture and the card cache are, and carrying no key,
address or credential; it builds no URL**. Settings → Connection details
(`ConnectionDetailsPage`) draws it: **Link timing** (`LinkTimingSummary.lines`, one per route ×
kind — `away · state · 24 trips · 2.9 s typical · 5.1 s slow` — then the
newest `LinkTimingView.shownSamples` (20) trips one per row, the back leg
always `(est.)`) and **Mac's own figures** (the fetched `timing` entries'
sentences verbatim, only where the Mac sent any); the access log's list is
filtered to `kind != "timing"`, every line wraps, and the widget's client
records nothing. The
Mac's half is `docs/transport-contract.md`, *Every phone request is
timed*. Pinned by `test_phone_remote.py` and `LinkTimingTests.swift`.

**A page link opens the page.** The phone offers no saved copy and no
account email: both stay on the Mac (`docs/launch-accounts.md`, *A page opens
for every account*).

## The phone opens a card, not a screen

Agent details, board cards, saved decisions, changed files and
notifications share one sheet presenter on `ContentView` (Catch up is a page,
*Catch up is one list*, below). `PhoneSheetRouter`
keeps at most three subjects: following a link appends, the same subject
refreshes, and a fourth replaces the top. Back removes one subject; Close or
a swipe clears the trail. A notification tap resets it to that receipt.
The presenter's identity stays stable while the entry's own UUID replaces
its content, so a covered list never tries to present a second sheet.
The wrapping header names the subject in body text and offers Back and Close —
one 44×44 `xmark` top-trailing, spoken as Close (UI audit B1).
Each trail entry has its own stable UUID, even when two entries name the same
subject; Back restores the earlier entry's view identity. It retains its unsaved
editor and reply text, including the
card's dirty/conflict and revision context, while its view is away. Returning
does not reseed those drafts. Armed controls, dictation and terminal watches
still end with the departing view. These objects are memory only, bounded by
the trail and discarded on pop, replacement or Close, except that a rung
restored from the saved place starts with the draft text and agent page it
was saved with (*The phone comes back where you left it*). A resolved notification
page is retained only after the original receipt checks succeed; Back may read
it after consumption, but never after a lock, pairing change or new receipt.
A card screen draws its WAITS ON section and the Add picker under EDIT CARD
only where the board says `dependencies_supported` (`docs/card-dependencies.md`).
A Done card that remembers its branch draws **review and merge**
(`docs/card-worktrees.md`, *Review and merge*): a **CHANGES** fold row under
MORE (`CardSections.Section.changes`, in the Done and ended orders behind MORE)
that reads the sealed `card_changes` page **when the row opens** — commits,
files with `+n −m` counts (the list arrives tests-first, each row decodes `is_test`; the phone draws no heading yet), a file's changes on a tap (the listing's index and
the tip it was read at) — held for the screen's life and read by nothing else:
never the poll, `backgroundRefresh` or the widget. **MERGE** and **Fix** are
held five seconds with Undo (`CardPress.hold`) and go into the receipt queue
(`client.enqueueHeld`), MERGE echoing the
page's `branch_tip` as `expected_tip` (`PhoneCardAck.mergeFields`); **Run
review** is one press (`.reviewRun`). They are drawn only where the shared rule
(`CardMerge`, byte-pinned with the panel by `test_card_merge_rule.py`) offers
them (the rule includes the Mac's `merge_offered` on the card: a Failed or
open hand-check offers none of the three, an older Mac's absent key reads false;
Fix also answers `unsaved` and `folder_dirty`, uncommitted work in the card's folder)
**and** the Mac's marker is true (`merge_writable`, `review_run_writable`,
`card_changes_supported`); an older Mac publishes none and the phone shows
none. The card's line (`merge_line`, `merge_state`, `review_verdict`,
`review_running`) is the Mac's words verbatim, amber where the merge needs the
person, and the receipt judges MERGE by `merge_state` moving
(`ReceiptEffect.cardMergeState`) and Run review by `review_running`
(`.cardReviewRunning`); each also lands when the card's `merge_line` (or, for a
review, its `review_verdict`) differs from what the press saw, so a merge that
ends in the state it began in, or a review that answers between two polls,
still settles. These two effects are never judged "already landed" before sending (`evidenceBeforeSending` says no): a line or verdict that moved for another reason must not drop a queued MERGE or Run review; the Mac dedupes the token and refuses in words.
**Review & merge** (`board_review_merge`, 15 Nov 2026): where `review_merge_offered`, a Done card's line verb (armed, then sent), the opened card's list and the card screen, also with a manual check open; judged like Run review; `review_merge_running` draws "Reviewing…" (`docs/card-worktrees.md`). The CHANGES section draws `review.rubric_lines` verbatim above the ahead/behind line while `review.current`.

**Clear** (5 Dec 2026): a Done card whose `merge_state` is `merged`, with neither Fix nor Review & merge left, wears an `xmark.bin` line verb (armed in Delete's slot, then sent; the opened card lists CLEAR). The send closes the card's terminal first when its link is still `live` — `close_terminal` with `by_person`, posted and awaited, so a refused close deletes nothing — then deletes the card with `board_delete`, whose own live-run refusal still applies (`PhoneCardSwipe.finishOffered`, `BoardView.pressSwipeFinish`).

| Subject | Ordinary text | Accessibility text |
|---|---|---|
| Agent, past question (`decision`) | Medium, draggable to large | Large only |
| Card in In progress | Medium, draggable to large | Large only |
| Card in Prep, Backlog or Done, changed file, notification | Large only | Large only |

`PhoneSheet.swift` holds the five Foundation-only rules on `PhoneSheetKind`;
`answers(_:column:)` names the answering cases, the agent, a past question and a
card in In progress, and the card's column is the one subject fact the table reads.
`PhoneSheet` exposes them without re-deriving them. A keyboard opening grows
the sheet to large; the terminal cover's keyboard leaves the sheet height
alone, and hiding a keyboard never shrinks the sheet automatically. Changing
subject or Dynamic Type re-applies the initial size. **The cover claims the
keyboard only after presentation has settled, and Done (or a swipe) resigns
it before the cover comes down.** The sheet's detents are stored and not
restated while the cover is up: restating a detent sheet under a
first-responder full-screen cover is the crash. `terminalPresented` is a
flag the keyboard observer reads, not a published property that would
rebuild the sheet. Every text box has a hide-keyboard button while
focused, and while typing the sheet folds its lead and verbs so SEND
stays visible (`test_phone_keyboard_hide.py`). The frame enables finite
entry decoration and draws the same Signal background as the tabs, without a
reading overlay.
An unresolved or unavailable notification refuses a swipe; explicit Close
still consumes its receipt. Resolution retains the pairing and sequence guards.

Agent details lead with identity, the card, the question and the answer
controls. The origin lines, the cast quote, the facts, command and message
remain below in the same scrolling column.

**The agent sheet's half height is a glance.** Under the name sits one status
line — `AgentSheetLead.statusLine` over `PhoneAgentFacts.head`, the agent's
age (`FleetAge.text` at the snapshot's own stamp) and its context
figure: "Working — running Bash · 1h · ctx 20%↑" — wrapping, never capped.
A waiting agent's question (`AgentSheetLead.questionText`, the words Details
draws too) sits right above its answer controls in the chat's `askBlock`
(`CommChatView.ask` reads `AgentSheetLead.questionText` off the row). The agent's Chat is the Comm chat (`CommChatView` under the
agent's name): tool calls and their results leave the page, as on Comm —
the step in progress shows on the working line and the step count in the
receipt, and the raw terminal still shows every call. Only Comm's helper
pane still folds tool runs into a dim `⚙` line (`ConversationFold`). The frame puts its detent in the content's environment
(`phoneSheetDetent`, a `SheetDetent?`) and the lead's still is 40pt at half
height and 96pt dragged up or outside a sheet (`AgentSheetLead.stillSize`).
Permission asks, notification cards and the low-priority offer keep their
full shape; Review & merge (on the session's own Done card, the card screen's
rule), Close, Hide, Stop and Delete share one row of small buttons, each
armed before it fires, Close's sentence drawn only while it is armed or in
play. The rules are Foundation-only in `AgentSheetLead.swift`, run under
`swiftc` by `host/tests/test_phone_sheet_lead.py` and on the phone job by
`AgentSheetLeadTests.swift`. **Terminal opens a full-screen cover** from the agent sheet;
Done selects Details and returns to the sheet. Its stream and width release
still follow the existing terminal watch and pane disappearance. Composer,
profile, Pipeline and the two Usage report screens retain their existing
(push) navigation. The reports are pushes inside Usage, absent when the
Mac does not publish the flag, fetched on appear not on tab visit.

**The agent sheet swipes to the next agent that needs you.** A horizontal
swipe on the sheet's header — leftward next, rightward previous — replaces the
top rung with the neighbouring agent in the Needs you order as drawn at that
moment (`PhoneInbox.groups` over `decisionItems`, session targets
`uniqueAgent` resolves, card entries skipped), through
`PhoneSheetRouter.replaceTop`: a fresh entry state, so the content remounts,
the arrival caption plays again and the detent re-aims; the trail does not
grow and Back returns to the list; the displaced rung's typed reply is parked
in the place store's orphan drafts and returns on the next open of that agent,
memory only; the ends stop with no action; the gesture is
`.simultaneousGesture` on the header row only, never the body, and the
whole row takes it (`.contentShape(Rectangle())`, so the blank space right of
a short name counts); VoiceOver has
"Next waiting agent" / "Previous waiting agent" on the title where a neighbour
exists. The rules are Foundation-only in `AgentSheetSwipe.swift`, run by
`host/tests/test_phone_sheet_swipe.py` and `AgentSheetSwipeTests.swift`.

**The Board's cards draw no state-mark glyph** (`AgentStateMark`): they say
the state in `CardStateRule`'s words. The agent rows keep the mark.

**The card sheet swipes to the next In progress card.** The same header
swipe on a card in In progress (the seed's column, the fact the detent reads)
replaces the top rung, through `PhoneSheetRouter.replaceTop`, with the next
In progress card in the order the Board tab draws that row at that moment:
the snapshot's cards narrowed by the Board tab's stored project choice
(`BoardProjects.matches` under `FleetProjects.resolve`), those waiting for the
person first (`CardSheetSwipe.order`, the order the Active stage draws). A fresh entry state, so the card is fetched afresh, the
caption plays, the sheet re-aims to half height and the arm is let go; Back
still returns to where the card was opened from; typed text is parked as a
reply is and returns on the next open; the ends stop; a card in Prep, Backlog
or Done takes no swipe (`swipeLane`, one lane for both kinds, so the mark
below stays the agent lane's); VoiceOver has "Next In progress card" /
"Previous In progress card" on the title where a neighbour exists. Rules in
`CardSheetSwipe.swift`, run by `test_phone_card_sheet_swipe.py` and
`CardSheetSwipeTests.swift`.

**The sheet's header says where you are in Needs you.** While the swipe is
available — the sheet's agent is in the flattened Needs you order and that
order holds two or more — the title carries a small dim `2 of 5` as a trailing
run of the same text (`PhoneSheetFrame.titleText`, `AgentSheetSwipe.position` /
`mark`), read from the same `waitingOrder` at the moment of the draw so it
moves as agents are answered; hidden with one waiter, with a subject not in the
list, and on every other sheet kind. It is a run, not a slot: Back, the
caption and Close keep their room and the name wraps, never clips. At
accessibility sizes (`AgentSheetSwipe.showsMark`, the environment's
`isAccessibilitySize`, read not measured) the run is dropped and the name
yields nothing; VoiceOver reads the title as `Elliot, 2 of 5 waiting` at every
size (`spokenMark`), beside Next / Previous. Pinned by
`host/tests/test_phone_sheet_position.py` and the position block of
`AgentSheetSwipeTests.swift`.

**A finished agent's report reads as on the Mac**: the sheet draws
`work_report` through `WorkReport` (byte-pinned, `test_work_report_parse.py`)
as labelled sections, Unchecked numbered; the status line and Needs you lead
with its headline, parsing nothing. A row never does: it names what tapping
it opens — the sheet's card line first (`AgentDetailView.cardLine`), the
Mac's `ProcessRow.baseTitle` rule. An older Mac sends none
and the raw report is drawn; no push (S3).
When the report lists unchecked steps and the session's own card carries a check
(`WorkReport.flagged`: the card's own `session_id`, never a refinement, the daemon's
`manual_check_due`, and steps written) the Unchecked caption reads
`UNCHECKED (n) · flagged on the card` (`WorkReport.uncheckedCaption(count:nothing:flagged:)`,
the count kept; a "nothing unchecked" report never says it) and is a press: on the Mac it opens
the Checks window on `manual_check_path` (the card itself where the flag has steps and no file),
on the phone it opens that card over the agent sheet, Back returning. An unflagged
report keeps today's caption.

**A card opens on its state** (*A card shows its state first*, below): the
sentence, the one bar at the bottom, and three tabs. The Plan tab lists the
questions the plan recorded (`decisions`, a sibling of `timeline` on the
sealed card read, `CardFull.decisions`, tolerant; read-only, nothing
re-derived from plan text). **Mark as checked** and **Mark as read** are
drawn only where the Mac states its own marker (`manual_clear_writable` /
`review_writable`, absent decodes false) and the card is due
(`PhoneCardAck`), echoing the steps or the close identity on the live
snapshot card at the tap, never the cache, so the Mac's store WHERE refuses
a stale picture in its own words.

**A card opens at full height**, so the bar is under the thumb; an In
progress card can still be dragged to half, and the keyboard grows it one
way, as every sheet. A card draws its own top bar (`PhoneSheetChrome`: Back,
Close, the sideways swipe and its spoken names); where a card is pushed
without the sheet's frame the bar draws Back.

Pinned by `test_phone_sheets.py`, `SheetPresentationTests.swift`, and the phone
text, accessibility, decrypt and terminal-tab contract suites.

## A card shows its state first

(22 Dec 2026, `plans/2026-12-22-phone-redesign-5-card-state-first.md`.) A card
says in one sentence what is happening, and one bar at the bottom holds what
can be done about it. The bar is there in every state of a card: it has no
condition, and `CardBarRule.face` returns a value with words for every input.

**The sentence** is `CardStateRule.read` (`CardStateRule.swift`, Foundation,
read by the screen and by the Board so they cannot disagree). First match
wins:

| When | Says |
|---|---|
| the session waits, or a decision is parked | "Mira needs your answer", and how long |
| nothing to do | "There is nothing to do here" |
| a check is due | "One thing for you to check" |
| the last start failed | "Not started", the Mac's reason |
| queued | "Second in line" |
| starting, being planned | "Starting", "Being planned" |
| in progress and worked on | "Building" or "Checking the work", the time left |
| in progress, nobody | "Nobody is working on it", or "The agent stopped before closing the card" |
| Done | fixing, its place in the review line, being reviewed, merging, the merge stopped and why, the review said stop (on the test limits alone, by `limits_stop`: "Test limits approved. Waiting to merge", which asks nothing, or a limit that waits for your yes, was never asked, was kept, or a branch changed since), merged and live, merged, report ready, ready to merge, done |
| otherwise | waits for another card, planned and ready, an idea |

**The verbs** (`CardVerbWords`) are Start, Start in a new tab, Plan it,
Approve the plan, Approve and start, Mark as done, Review & merge, Merge, Let
Mira fix it, Passed, Failed…, Mark as checked, Mark as read, Turn into a card
and the answer's own words. Each is **held five seconds with Undo**
(`CardPress` over `LookPresses`): Face ID is asked first where the phone is
away, fields and echoes are read off the live card at the tap, the held send
carries only those, and a lock or the background sends it at once
(`PhoneClient.enqueueHeld`; away with no Face ID pass the press is recorded as
not sent, never sent). Of two answers to
one agent's question, held on its card and on the Dashboard or in Needs you,
the later press wins and the other is dropped unsent (`AnswerBox.pick`).
Approve and start is two presses in that order; where the approval does not go
through, its Start is not sent and says so (`ReceiptLedger.approvalStop`). **Ask first**: Remove…, Start without a plan, Start the
changed plan, and Mark as done while a session is at work. **Sent at once**:
Run review, Take out, Move up, Move down and a typed message.

**The bar** (`CardBarRule.face`), first match: the text box the person opened;
Undo; a refusal with its way out; the queue's word; "Removing"; Approve the
plan (tab Plan); the message field (tab Work); the session's answers, or
Answer, which opens the agent; the parked question's choices, or its box; Passed and Failed…
or Mark as checked; Mark as done; the message field or the state's words while
work is running; the place in line with Take out; `CardSections.nextAction`'s
verb; the state's short words. The menu holds every other verb, Remove… last,
and is one list in the bar and the top bar; the Edit page draws none.
The answers take at most 420 points, and on a short screen only what is left
under the state and a three-line question (`LookBarScroll`); the rest scroll
inside the bar, so it never opens over the question it answers.

**Ask for a change** stands under the state panel on a finished card's
Summary (`PhoneCardLayout.asksForChange`), against a Mac that keeps the words,
while the box is closed and the card is not merging; a merged card shows it
too, as its menu does. It is a plain button on the page, never the bar's: the
bar keeps the one filled verb, and the menu row stays. It opens the *What
should change?* box, and the page scrolls to it from there, from the menu row,
the "Move to" rows and Edit alike, again on each press with the box already
open. The box shows four lines and scrolls inside itself past eight (two and
three at the largest text sizes); a text over the limit says by how much. At
those sizes the example under the field is not drawn; VoiceOver still speaks
it as the field's hint.

**Three tabs and three pages** (`PhoneCardLayout`): Summary, Work, Plan; the
pages Details (cost and time, branch and merge, how the run went, who worked
on it, where it came from), Edit and the scout's report, all inside the one
sheet with Back. A card that asks something of the person draws rows "What
changed" and "The plan" in place of the tabs on Summary. A new card or stage
returns to Summary. **Edit** saves its boxes and choices with the one check
mark as one guarded `board_update`, then moves the stage; closing keeps the
draft; a card changed on the Mac too shows only the parts that differ, each as
"On this phone" or "On your Mac". The priority slider moves in fives, never
rewrites a number nobody moved, and No opinion is its own button.

**One set of tabs:** `CardSections.Tab` is Summary, Work and Plan on both, and
`PhoneCardLayout.Tab` is that type; Messages and Edit are pages, not tabs. The
Mac counts work and says a plan's state in its tab words (`tabText`); the
phone shows the bare names. `CardSections` stays byte-equal, and
`PhoneCardLayout.home(of:stage:)` gives every section of it a home on the
phone, with no `default`, so a new section does not compile without one.

Pinned by `test_phone_card_state_first.py`, `CardStateRuleTests.swift`,
`CardBarRuleTests.swift`, `PhoneCardLayoutTests.swift`.

## The Board shows one stage at a time

(Redesign step 6.) The Board tab is the project row, the stages and one
stage's cards. **It opens on Active** (`BoardStage.launch`) each time the app
is opened; the stage is view state, never stored.

**The project row alone is pinned.** `PhoneProjectStrip(pinned: true)`, 44pt
at the ordinary text size: chips in the new look, `All` first, a chevron on
the chosen project (pressed again it opens its screen); with no project
listed nothing is pinned. A change of project or stage lands the list at its
top. A chip tap that changes the project counts `phone_board_project_chosen`
(`scope`, `scrolled`, `where`; never a name; the Dashboard's strip sends the
same event with `where` `dashboard` and no `scrolled`). The Mac's refusal of a + or a hide is
drawn under the row. The project outcomes block is on the project's own
screen.

**The stages** (`LookSegments` with `counts`): Prep, Backlog, Queue, Active,
Done, a number under each, spoken "Queue, 8 cards"; they stack where the
names do not fit on one line. A Mac that publishes no places has no Queue
stage and its queued cards stay in Backlog and Prep. The number is the Mac's
tally under ALL and the drawn cards under a project, plus the ones known
to be missing: a big board arrives in parts (`ShortRow.swift`,
`docs/transport-contract.md`), so a stage is never drawn as 0 or as empty
while the Mac holds cards of it. A line under the list says how many are not
here yet, with Try again where the read failed; an older Mac that cannot
split them by project reads "12+". The card cache keeps its copies meanwhile.

**Done stands in bands** (`CardStateRule.doneOrder`, `DoneBand`): Now (merging
or in review), In line (by place), Needs you, Ready, Finished, each under its
heading; a card a Lead has without a place is last in Ready. The status comes
from the Mac's `merge_spot` (`docs/card-worktrees.md`, *Review and merge*),
worded by `CardStateRule`: "Merging" and the check, "In review", "Next" or
"2nd in line" with the reason and the Lead's name, "Delta has it", and a
stopped card adds the Lead's name. Each row offers one press or none:
Review & merge only where nobody has the card (`offersReviewMerge`, also the
swipe, Merge all and Quick decisions), Fix on a stopped one, and **Do next**
where the Mac offers it (`board_queue_move`, `before_id` `"first"`, held five
seconds with Undo). The second line is the reading's detail and time; in the
line the place number stands where the portrait would. The thin line says
"1 needs you, 3 in line" when either is above zero. Sort by newest works inside
Ready and Finished.

**Order** (`BoardStageRule`, `BoardStage.swift`), outside Done: the cards that wait for the
person first (`CardStateRule.read(...).waitsOnPerson`), then the others, each
half in the Mac's order; nothing moves while a finger is on a card. In Queue
nothing that waits is lifted out of its place. Done sorts newest first only when its menu asks, for this
visit. Prep and Backlog fold an epic's cards into one row (`BoardEpics`,
byte-pinned with the Mac); a card of it that waits is still listed first, and
the row opens the epic's page: how much is done, its cards in order and
**Start the N planned** (`board_start_epic`, sent with `post`). With epics hidden
on the Mac (`board.show_epics`, absent is on) there is no epic row and no
*Epics* page: every card is listed. The phone has no switch of its own.

**The order inside a stage is the Mac's** (`board.sort_by`, `board.sort_turned`;
absent is Score): `BoardSort`, byte-equal with the Mac's, sorts a stage's cards
and, inside each project, the Queue's line, each card keeping its place number.
It works through one memo per list, so a redraw compares and does not sort. The
thin line says the order ("sorted by name"). Under another order the Queue has
no ranking drag and no handle and opens at its top; the Queue's *Sooner* and the other named presses
stay, while Prep and Backlog lose *Sooner* and the card screen its Move up and
Move down. Done's *Sort by newest* wins there while it is on. The phone has no
choice of its own.

**One card** (`BoardTile`) is the card screen's own pieces: the state words
of `CardStateRule`, the chip, the progress bar, the face (in Active the
area's lead stands in where no agent is bound), and its score after its small
words ("P 97"; nothing where nobody scored it), in the Queue's lines too. A tap opens the card. A held
press, a queue mark, `Deleting…` and every refusal are on the card.

**Swipe right for the next step, left for the rest** (`BoardSwipeRow`; the
arithmetic is `PhoneCardSwipe`, the table `BoardStageRule.next` / `rest`).
Prep and Backlog: Plan it or Start; Sooner and Remove. Queue: nothing on the
right; Sooner and Take out. Active: Answer, or Mark as done only where the
Mac says nobody is working on it. Done: Review & merge or the fix; Clear on a
merged card. A side with nothing does not open, a full swipe fires nothing,
one drag never crosses from one side to the other, and a card being deleted
offers nothing. iOS 18 and later use a UIKit pan that the list's scroll pan
waits on; iOS 17 a simultaneous drag. VoiceOver has every button as an action
on the card. Each press follows the card screen's rule
(`CardVerbWords.confirm`): held five seconds with Undo, asked once, or sent
at once. A held press is written to the queue as its wait ends
(`enqueueHeld`), a terminal close included. It counts `phone_board_card_swiped`; another stage pressed counts
`phone_board_stage_chosen`.

**The thin line** under the stages has one fact and a three-dots menu, drawn
only where the menu has an entry (`BoardStageRule.menu`): Select cards
(Prep, Backlog, Done), Start all planned in a project (Backlog, asked), the
autostart switch and a project's "use the shared number" (Queue), and in Done
Merge all finished, Sort, Epics with nothing left to start, and Clear finished
cards (the count and membership token re-checked at confirm,
`ClearDoneScope`). A Mac with no Queue stage has the switch in Active's menu
with each project's counter as "run 3 agents at once".

**Queue** (`PhoneQueueGroup`) is the pipeline page's replacement. The project
row, the stages and the thin line stand above its list, which opens at its
bottom; where the stages outgrow their share of the screen (the largest text)
they scroll in place, never squeezed (`BoardStageScreenTests`). Per project: the figures (`BoardQueueLine`, byte-equal with the
Mac's), the whole line with the next card at the bottom, a drag that trades
with the ready card of its own kind it was dropped on (`BoardQueueRules`; the
order is held until the board reports it, the Mac refuses, or 15 seconds),
the VoiceOver moves Start sooner, later and next, and **Agents at once** with
minus and plus along the Mac's `parallel_choices`, presses within a second
sent as one. With nothing waiting, the projects at work keep their headings
and counters under the empty words.

**Done** words a finished card's next step on the card itself. It has the Ship
row (merged, not yet out, live this week, or nothing waiting) and, after a merge of several,
its result: "3 merged, 1 needs you", a Fix on the one that stopped and an
unfilled Review & merge on one that can still be merged, kept until closed
(`MergeRunRule`, the ids in `board.mergeRun`, dropped on un-pairing). The
phone's own "nothing has changed" is never kept as a card's refusal.
A merge of several is one queued press a card.

**Choosing several** (`BoardSelectView`) lists what could be ticked, the
ticked first; another project's card says why it cannot join. It closes with
Cancel, keeping the ticks for the visit; a press acts only on ticks that
are on the page and share a folder. It stays open while its press is held,
then closes once the Mac has taken a Start, or once a Plan or a Merge is
queued on the phone; a refusal keeps it open with the ticks. A hold where fewer than two can be
ticked says so under the card. A held press
on a card says when it starts.

**Ship** (`ShipView`) lists each project with what would go (other changes
unfold), whether the place is public and its run, the first shippable one's
button filled, Ship all below, releases whose notes open on their own page,
and Live; every Ship is asked once and sent with `post`, Ship all naming the
roots its question listed (`docs/deploy.md`).

**Empty** is one sentence and one button (`BoardStageRule.empty`); Done still
loading never says empty. With no board the page says so, when the Mac was
last heard, and Try again. Ideas not sent yet have a row in Prep.

Pinned by `host/tests/test_phone_board_stages.py`,
`host/tests/test_phone_card_swipe.py`, `BoardStageTests.swift`,
`BoardStageScreenTests.swift`, `BoardQueueRulesTests.swift`,
`MergeRunRuleTests.swift`, `ShipWordsTests.swift` and
`BoardPinnedProjectsTests.swift`.

**The phone's strip carries the Mac rail's tile marks** (1 Dec 2026), on
the Board (`ProjectChipFacts`, `FleetView.swift`; pinned above the list and slimmer; Agents
filters through its **Filter** menu instead): the
**`!` state mark beside the count** of sessions waiting on a person and the
**`▸` mark** while one works (`StateMarkView`), both from `Snapshot.projectChipFacts` with Lead Agents' rows
dropped (`CommRules.isMissionRow`), so a project reads the same on every tab
whatever that tab counts. The chip already shown, tapped again, **opens the
project's screen** (1 Dec 2026, below); ALL is its own pinned chip, so the way
back to everything is still one tap. The choice is **one** for every tab, not
one each (*One project choice across every tab*, below). At the end of the
strip a **+** lists the hidden projects (`addable_projects`) and shows the one
chosen, and the project screen carries **Hide from the list** — both drawn
only where the Mac sets `project_show_writable`, absent against an older Mac
(`test_phone_board_project_filter.py`, `ProjectChipFactsTests`,
`ProjectChoiceTests`).

## One project choice across every tab

`PhoneProjectChoice` (`ProjectChoice.swift`, 1 Dec 2026) is the one stored
choice, `""` for ALL, kept under one `UserDefaults` key across a relaunch and
injected from `ContentView` into every tab and the sheet frame. Dashboard,
Agents, Board and the card sheet's swipe lane read it; none keeps
a `@SceneStorage("…project")` of its own. **Names are the board's open
projects** (`Board.projects`, the Mac rail's own list) on every tab. A live
session in a folder not on that list is drawn under ALL only, as on the Mac
(`ProjectRailRules.fleetTab`). A stored name the Mac no longer lists resolves
to ALL **on read** (`active(board:)`, `FleetProjects.resolve`, whose offline
keep is `board.available`); `sync(board:)` is the one write-back, run from
`ContentView`, and only forgets. Review's picker starts on the choice's folder
and follows it; it stays, because a review needs one root even under ALL.
Agents' filter offers no **+**. A pressed show or hide is held in `settlingProjects` until the board
lists the root as asked, the way the Queue holds a pressed preference, and
the Mac's refusal is drawn under the **+** and under Hide in its own words.

## A project has a screen of its own

The chosen chip pressed again (`ProjectChipFacts.press` answers `.open`)
pushes `ProjectScreen` (`ProjectScreen.swift`) on the tab in front only — the
push is keyed `(tab, name)` on the shared object, so one press never pushes on
five stacks. It is a navigation push, not a sheet kind. Top bar: the name and
how many agents are working; its menu holds **New idea here** and **Hide from
the list** (held with Undo, then `board_project_hide` with the `root`; the
screen steps back once the board stops listing it). Then: a paused project's
line with **Resume** (`board_merge_trip_resume`, behind
`merge_trip_resume_writable`; `docs/card-worktrees.md`); three numbers
**Active / Planned / Done**, counted as the Board's own stages are, each opening
the Board on this project at that stage (`PhoneRouter.openBoard`); **Working here** (the fleet rows and spare terminals); and
**About this project**: Changes, Plans and reports, What agents should know,
Results, Work folders (`ProjectRules`; a row the Mac does not serve is absent,
one that failed says "Did not load"). Those facts are read one after another
on appear and on a pull, never by the poll. The plan list is asked for with the
project's `root` (enrolled projects), held apart from the all-projects copy, so
its old plans are not cut by other projects' newer ones; where the Mac still
cut a list the count reads "At least N". Its Library is that project's alone:
plans by folder, notes by folder, and it never takes a link's asked part. A
`board_create` or hide refusal
is said in the Mac's words.

**The dashboard's speed-up strip** (`docs/speed-up.md`): `PhoneSpeedUpStrip` (in `BrandBar.swift`, mounted once on `DashboardView`, a card per project) draws every entry of `board.speed_up`, one card each with its `line` verbatim and, behind `speed_up_stop_writable`, a **Stop** that posts `board_speed_up_stop` with that entry's `root`. Absent when the list is empty; the phone cannot start one.

## Several cards are chosen on a page of their own

A half-second hold on a Prep, Backlog or Done card, or the stage menu's
**Select cards**, pushes `BoardSelectView` with that card ticked
(`PhoneCardHold`: 0.5s, 10pt, only where the Mac takes the stage's batch verb
and at least two cards could be ticked). The page builds the rows near the screen,
asks what is ticked once per pass, and redraws a row only where its facts
(`BoardSelectRowFacts`) changed (`docs/machine-load.md`). Tick, open and barred differ in
shape and are spoken; `PhoneRowSelection.admits` keeps Prep and Backlog to
one folder. The bar's one button reads **Plan n together** (`board_refine_batch`,
`enqueueHeld` under `batch:refine`), **Start n together** (`board_start_batch`,
`post` under `batch:start`, never banked; the Mac's report is drawn on
Backlog) or **Merge n** (`board_review_merge` per card). Each is held five
seconds with Undo (`BoardPress`, Face ID at the tap from away); the assistant
for every ticked card is behind the three dots (`board_update`, one receipt
per card). Ticks the new board no longer allows are dropped. Pinned by
`host/tests/test_phone_batch_refine.py`, `test_phone_batch_start.py`,
`test_phone_card_hold.py`, `RowSelectionTests.swift` and `CardHoldTests.swift`.

**A refining member says its place**: "card n of a batch planning session"
off `batch_rank` (rank only; the daemon publishes no size for a refinement
batch), drawn only while `refine_state` is `dispatching` or `live` in Prep. A
member the session never reached keeps that note verbatim as `dispatchError`.
Pinned by `host/tests/test_phone_card_batch_rank.py`.

## One decision list

Needs you is the live decision list, not a second waiting-only feed and not
Catch up (Catch up is the history, a page behind one row at the foot of
**Agents**, not above the decisions). Each subject is
one row: `s:<sessionId>`, `c:<cardId>`, `r:<run id>` (a review run waiting on
picks) or `p:<root>` (a project whose automatic starts are paused), stable as
the reason changes. The exception is a permission ask: **each open one is its
own row**, its id the subject plus `#<request id>`, with its own command and
its own Allow and Deny, oldest first (`asked_at`), and its line names the
agent's card after the project. The buzz and the Lock Screen card stay on an
agent's oldest ask.
Classification matches the Mac Inbox's **three kinds, named by what you
do**, in this rank: **Answer** (a permission ask or a question), **Look at**
(a card whose assistant has gone, or a hand-check somebody asked for),
**Stopped** (an agent waiting on somebody). The finer wire name
(`PhoneInboxWireKind`: `permission`, `question`, `ended_work`,
`manual_check`, `waiting`, `start_asked`, `review_picks`, `merge_trip`,
`decision`) is what `inbox_ack` is keyed on and ranks inside a kind. `decision`
is an **Answer**, appended last (raw value 9, the Mac's — 8 is the Mac's
`setting_proposed`, which the phone never lists — so every earlier raw value and
stored id is unchanged and both reducers name an entry alike): a card with `decision_due`, the question under it,
fingerprinted on the question so a new one unhides. It outranks everything
else the card is live under (`decision` → `needs_you` → `manual_check_due` →
`start_ask_id`, the same order in `Inbox.items`, `PhoneInbox.cardItems` and
`inbox_ack.card_kind_and_fp`) and opens the card, never the agent. `ended_work`
is fingerprinted on the card's published `needs_you_mark` (one per stop; empty
from an older Mac) and reads `needs_you_line`, then the run's report headline.
An older phone's one mark (`inbox_ack.LEGACY_ENDED_FP`) is accepted as the
current stop's, and the published acks carry a second, unsaved row in it, until
no paired phone runs such a build. `merge_trip` is a **Look at**:
one entry per `board.merge_trips` row, the Mac's `line` under it, fingerprinted
on the root and the trip's whole second; it has no sheet — a press pushes that
project's screen on the Dashboard tab (`PhoneInboxRoute.open`,
`PhoneProjectChoice.push`) and `opens` is true only while the board still
publishes the trip. **Nothing FYI is listed**: a ready plan is the Board's, a closed card
awaiting review is its Done column's, a burst alert is the phone's
Access log (gated on `board.accessLogSupported`). A session is admitted on
the shared rule (`Inbox.admits`, byte-equal; the count is the Mac's,
`docs/session-state-contract.md`, *The need-you number*): it is a **live** row — running, waiting
or sleeping, `PhoneInbox.liveBuckets`, the Mac's `Category.live` — that is
in the published waiting bucket, has a published permission, or has a
notification row; a nonempty question decides the *kind* and admits nothing
by itself, and a finished or abandoned row is never an entry whatever it
still carries — there is no phone-side dwell. A Lead's, the Chief Agent's or
Support's row needs a prompt, a question or a failed turn, and is listed under
no project. What only the Mac can show is counted and named in a last line,
"1 more waits on your Mac", and the page is never "All clear" while it is. A permission whose session
has no agent row is still one read-only item; a later matching row upgrades
that same key. A card is never merged with the session that worked it.
A card entry opens its live session's agent sheet, else the card
(`PhoneInboxRoute.sheet`; the Mac's `PanelView.open` alike) — except a
`decision` entry, which always opens the card: the answer box is there.

The tab badge and the top bar both read `Snapshot.needsYouCount`, which is
the length of that list: every entry blocks somebody. "nobody needs you"
appears only when the list is empty. A refreshed snapshot recomputes both
the rows and the count.

**Each entry is an ask card or a row** (*The answer comes first*, below),
in the list's own order with no headings, and nothing is clipped. A row
(`AskRow`) draws a face whose ring says it needs you (a glyph for an entry
with no live agent), the title, the project, how long it has waited (from
the frame's stamp and the row's idle figure; a card entry is undated, the
phone carrying no card clock), the detail in full — the question, the
agent's own one-line summary, a card's summary or steps — and Dark Army's
own line only where it has one (a card's `dispatchError`, then
`queueReason`; the orphan line for a permission with no row). VoiceOver
reads `PhoneInbox.spokenLabel`, which names the kind.

**An Agents row says its state in words**: its group's heading (*Waiting for
you*, *Working*), and the face's ring, which VoiceOver reads as *needs you* or
*working* (*Agents, the waiting one first*, below).

**The page answers asks and routes everything else.** A permission or a
question is answered on the page (*The answer comes first*); a row is one
press that opens the agent or card sheet, where the answer box, Mark done,
Reopen (a finished card: it asks what should change, and sends the words with
the move in one `board_reset`, only against a Mac publishing
`change_request_supported`; the column menu from Done to Prep or Backlog asks
too) and Mark checked / Mark reviewed (`board_manual_clear` /
`board_review`, with Passed / Failed as `board_manual_outcome`, each on its
own line of both phone tuples and carrying a current-state echo) live;
outcome accept/revise are not phone verbs. Navigation posts no action.
**An agent's entry also carries that agent's own verbs** (`InboxAgentVerb`):
a long press offers Chat, Open its card, Show the terminal, Dismiss and the
verbs in `menuOrder` (Hide, Low priority, Wrap up, Switch to local model,
Close, Stop), and the swipe offers Dismiss and **Close** alone, each gated on
the same `can_*` flag the agent screen reads and queued under the session. A verb that cannot be taken back asks once (`lookAsk`).
**One verb, one meaning: Dismiss** — the trailing swipe on any entry but a
permission ask (`PhoneInboxAck.showsDismiss` over the reducer's
`dismissable`), and **Dismiss all** in the bar's "…" menu. Either way the
entry leaves at once behind a 5 s Undo and `inbox_ack` is queued only when
it lapses (`AskPress.dismiss`; a batch is one Undo and one haptic) — a
daemon-shared hide published on snapshot section `inbox` until the question
changes, the kind changes, or the session or card goes; snooze stays
forbidden and there is no phone-side UserDefaults hide list. A *session*
dismissal also drops the row's notification card and demotes a `confused` /
`error` state to `idle`, so the widget, the Agents row and the Mac's strip go
quiet with the list; a card dismissal is the hide alone. An older Mac
(`inbox.available` false) draws no Dismiss control. A refused dismiss is the
Mac's own words under the row, in the warning colour. There is no Delete on
the list.

Pinned by `host/tests/test_phone_inbox.py`, `host/tests/test_phone_needs_you.py`,
`PhoneInboxTests.swift` (`testOnlyAnAnswerablePermissionOffersAVerdict`,
`testVerdictArmIdNamesTheRequestAndTheBehavior`,
`testVerdictWordsArmAndSpeakInPairs`) and `DecodeToleranceTests.swift`.

## The verbs are one word list

Stop, Delete, Hide, Dismiss, Close terminal, Low priority and Switch to local model are spelled
the same way on the Mac and the phone (25 Sep 2026,
`plans/2026-09-25-usability-accessibility-pass.md`). `ios/BobPhone/Verbs.swift`
is Foundation only and byte-equal from `enum Verbs {` down with the panel's
copy: each verb's plain label, its armed "really?" label (Hide and Dismiss
fire on the first press and arm to their own word), the spoken form, and the
one no-undo sentence Close terminal carries — the Close dialog's title. The
agent screen's quiet verbs, `InboxAgentVerb.label` and the Needs you swipe
read it; the Mac's `WrapUpBar`, `LowPriorityBar`, `StopBar`, `DeleteBar`, the
row's Hide and the triage legend do too. What a press does is still each
caller's, with the same actions and fields; only the words moved. Dismiss
also clears a finished Agents row (`dismiss_finished`). Pinned by
`host/tests/test_verbs_shared.py`, which runs the table under `swiftc`.

## One sheet, two buttons

An agent opens as **one sheet at half height** (redesign 4b): the face, the
name and one state line with the menu; what it asks and the answers, or the
last thing it said; its card; and two buttons, **Chat** and **Details**, which
open at full height with Back. The Mac's agent detail has tabs (`DetailTab`);
the phone draws none and holds no copy of that rule. Its own is `AgentScreen`
(`main`, `conversation`, `details`, `terminal`, the raw values a saved place
holds). **This is a recorded exception to the two clients drawing alike**: on a
phone the person came to answer, and an answer must not be a tab or a scroll
away. Pinned by `test_phone_agent_sheet.py`, `test_detail_tabs.py`,
`AgentSheetTests` and `AgentSheetPicturesTests`.

**What the sheet says by state** (`AgentSheetLead.state`): *Asks a question*
(the question, its options and *Something else…*), *Asks permission* (what it
wants, the command in mono, Deny and Allow), *Waiting for you* (the last
message), *Working* (the card's journey and what is happening now, helpers),
and resting (the last message). One filled green button per state: the
recommended option or Allow where it asks, else Review & merge where the card
offers it, else Chat. A session that hit its usage limit is offered Low
priority or Switch to local model there with the Mac's sentence, and an agent
whose report says Dark Army needs a rebuild offers Rebuild & restart above the
two buttons, asked once. Text is never cut; the page scrolls and the buttons
rest at the bottom where everything fits.

**An answer is held five seconds with Undo** (`AskPress`, `AnswerBox`), a
permission verdict and a single option alike. Several questions, or one that
takes several answers, are walked one at a time ("1 of 3", Back, Next) with
one **Send answers**, held the same way and sent as one request. A question
that changes under a held answer drops it. *Something else…* is the one place
on the sheet words are typed, kept beside the picks (`AnswerDrafts`) while Chat
or Details is open and saved with the chat drafts (`PhoneClient.setOwnWords`).
Once their question has gone they move into the agent's chat field, after what
stands there, and the sheet says *Your words are in Chat.* A message to the
agent is typed in its chat.

**The menu** (the "…"): *Copy its last answer* (stays on the phone), *Open its
card*, *Show the terminal* on a hosted row; then the verbs in
`InboxAgentVerb.menuOrder`, offered by the same rule as the Agents list and
held or asked by `AgentPresses`; *Delete* for an abandoned agent, asked once
and re-checked by the Mac. A held verb's Undo, the queue's word while the Mac
has not yet complied and a refusal are drawn under the head on every page
(`AgentVerbLines`).

**Chat is `CommChatView` under the agent's name** (20 Dec 2026):
`ConversationScreen` is a thin container — the chat's own header
(`ChatHeader`: Back, face, name, state, the same menu), one
`CommChatView(name: "nickname · provider", takenMark:…, asksInField: true,
showsStep: true)`
that owns the one watch, catch-up and follow loop, and **one message field**
(`MessageField`, without pictures) pinned under it as a stack sibling, never
an overlay, drawn whether the agent is working or stopped. An open ask stands
where the field is (`MessageAsk`); where `channel` is false one dim line says
the message may be turned down. Words typed into the sheet's old reply box are
moved into the chat's draft store, written to disk before the old box is
emptied. Tool steps are not drawn (the working line names the step under way,
each receipt counts them; the raw terminal has them all). Turns are
oldest-first, newest at the bottom: a right-hand bubble for the person,
`MarkdownText` for the agent under its name once per run (a new reply fades
in whole, `CommPhoneArrival`); the helper conversation pane (Comm's helper
tab) still draws one dim `⚙` line per tool run (tap for brief and a one-line
result, never the bytes). Follows new turns only at the bottom; scrolled up, a
`↓ n new` row above the message field goes to the foot, and never paints over
the page. **The tab is live while it is watched (26 Sep 2026,
`ConversationLive`):** a message sent from it is drawn at once under the
turns as an echo marked `sending`, then "sent · not seen by the agent yet"
once the Mac took it, read from the press's own receipt — **never
"delivered"**: the Mac's 200 is a line written to a channel or terminal
with no acknowledgement behind it, and a message pushed mid-turn was once
marked delivered and never reached the agent (13 Oct 2026). The journal's
person turn with the same words, written after the press, replaces it. A
taken echo still unrecorded after three minutes stays for half an hour,
orange, saying it was not received (and no longer holds the fast follow);
one never taken is dropped then, and a refused or stuck one at once (the
refusal comes back into the message field). While the agent is `running` or an echo waits, the page is
followed quickly — at home one small conversation page about every second
(`PhoneClient.followConversationOnce`, one ask at a time, `fetchConversation`
unchanged); away, the Mac's own socket push asks for the page
(`tookPush`), never a faster relay loop — and the check-in cadence below is
untouched. The chat's working line says what the agent is doing, only while
it is working; while it compacts, `CompactingLine` stands under it (alone when
idle), on the agent sheet's chat too, and an idle sheet's header says
Compacting.
Answers arrive a whole message or tool call at a time: a journal is written
per message, never per word.
`ConversationCacheStore` is pairing-stamped, pruned at five days.
Catch-up 40 hops at home, 3 away; never `backgroundRefresh`. When the
hops left cannot reach the present (`ConversationCatchUp.jump`), the cursor
jumps to the last page and lands it as a reset — the newest turns first,
never minutes of paging from turn 0. Pages persist once per catch-up, in
order. Absent
`conversation_supported`, Conversation draws one sentence.

**Details is one list** (`AgentFactsView`): the status, the **latest message**,
then the groups **Run** (time, cost, context, tool, helpers), **Where**
(project, branch, provider, model, command, where the terminal is) and
**Origin** (origin, hand-off and area lines, the quote, still one line), the
message queue, the goal's page or the card's journey, the run's rails and
**Collaboration** (`AgentSheetLead.DetailsSection`, `PhoneDetailsSection`,
`PhoneFactRow`). Each fact is a labelled row whose label stacks above its
value at an accessibility text size. A **Chat** button stands under it.

**The card's journey** (`CardJourney`, 26 Sep 2026; `JourneyRail` on Details,
five dots on the sheet of a working agent): on a session working
or planning a card, five stops — Idea, Plan, Build, Check, Done. The current
stop comes from the board card alone (column, link, refinement, manual
steps); a passed stop's time comes from the card's timeline, from its first
moment to the earliest later moment of a stop after it, and reads blank
where either end was never witnessed or no later moment follows it (an
agent's own close writes `submitted` and `moved_done` at one instant, both
Done). Under the rail, the Mac's own open line (`CardTimeline.openLine`),
aged on the phone from the report's `generated_at`, drawn only while the
report was read under the card's current `CardJourney.fetchKey` — every
field `open_state` reads — so a caption from before a move or a review is
never shown after it. The timeline is the card screen's own `card` read,
asked only when that key has moved since the held report: never per minute
and never on a mere return to the sheet; an overtaken read is dropped, and an
older Mac gets the rail untimed. `CardJourneyTests`.

**Each agent reopens on the page it was left on.** `AgentScreen` `main`,
`conversation` and `details`; the raw screen is a full-screen cover reached
from the menu (`AgentScreen.offersRaw`), and closing it returns to the page it
was opened from. `AgentScreen.terminalAttached(hosted:screen:)` is true only
there and is the one thing `syncWatch()`, the cover and its keyboard ask, so
the phone asks for the terminal only while its screen is up and the Mac may
take the pty's width back everywhere else. **The page is remembered per
agent**: per session id, memory only for this app run (`AgentPageMemory` on
`PhonePlaceStore.shared`, never a field of `place.json`), written whenever the
page changes and consulted once, by a new agent rung
(`PhoneSheetEntryState.opensFromMemory`, set by
`PhoneSheetRouter.freshState(for:)`). The raw cover is remembered as the page
under it (`PhonePlaceRules.restoredScreen`) because it is a live socket
claiming the pty's width and must only open when asked; a remembered Details
yields to the sheet while a permission ask, a question or a notification card
is open (`PhonePlaceRules.rememberedLanding`), because Details draws no
answer. A request for the terminal and a Back or restored rung's own page win
over the memory; a Catch up decision or a notification's held page never
consults it. Swiping the head to another waiting agent is a fresh rung and
lands on that agent's remembered page. Entries are pruned against all five
buckets on each live picture (`pruneAgentPages`, never on the empty
placeholder) and dropped on un-pair and on a pairing change; an agent never
opened lands on the sheet. The Mac's memory
(`docs/panel-window-contract.md`) is separate and shares nothing.

## The terminal is a real emulator, and it is the one exception

A Dark Army-hosted terminal on the agent screen is **the same emulator
the Mac's window uses** — SwiftTerm, in `ios/BobPhone/TerminalPane.swift`
(`PhoneTerminalPane`, `PhoneTerminalHost`), fed the same bytes: at home
from one held-open sealed stream (`SealedTerminalStream`,
`docs/transport-contract.md`'s terminal section), away from the poll
(`PhoneClient.fetchTerminalBytes` → `onTerminalBytes`, a `painted` frame
resetting the emulator first). The bytes go straight into the view,
never through `@State`; the coordinator is the panel's reconnect pattern
(`setup(isReset: true)` on every attach, a generation on every callback,
1 s / 2 s reconnects, the resize debounced) and cancels the socket on
`.background` **alone** — `scenePhase != .background`, never `== .active`:
a Control Centre pull, a banner and the away Face ID sheet all drive the
scene inactive, and tearing the socket down for one of those costs a fresh
`_home_open` (a disk write), a re-armed away lease and a whole repaint.
Coming back out of the background attaches afresh with a fresh paint.
**A stream that cannot open says so**: the reconnect doubles its wait to
`maxReconnectDelay` (30 s), writes a note from the second close, stops
after `maxAttempts` (6) and stops at once on a 409 — the Mac saying it
does not host this session — and then the pane says *The connection to the
terminal was lost* over the screen, with **Reconnect**. Keys are
SwiftTerm's own keyboard and its Esc/Ctrl/arrow accessory bar, sent up
the stream at home and as `terminal_input` `bytes` away (in order, one
receipt behind the last, through `post`), with no phone-side rule about
what may be pressed. A key pressed before the stream's head has landed is
**held** (`pendingInput`, ≤ 4 KiB) and sent the moment it does; a key that
cannot be held is reported (`onInputDropped` → the pane's note), never
swallowed. Away, keys are **batched** (`AwayKeys`, 26 Sep 2026): only a
committing key — Enter, Ctrl-C, Ctrl-D, a lone Escape — sends at once;
letters, Backspace, Tab and arrows wait for a 0.8 s pause. Each batch is one
write against the Mac's **own key bucket**,
`RELAY_MAX_KEY_WRITES_PER_MINUTE` (10 a minute, beside and never from the
writes bucket, so typing cannot spend an Approve's allowance). The phone
mirrors that bucket (`AwayKeys.Budget`) and **holds** a batch the Mac would
refuse; a `too many remote requests — slow down` that comes back anyway
puts the keys back in front, in order, and retries — no key is dropped for
the rate, and the pane removes that refusal's receipt, so no REFUSED line or
agent-screen note stands for keys that land seconds later. Held keys belong
to the session they were typed into (`pendingFor`): a pane re-aimed at
another agent first sends them to the session they were typed into, as Done
does, so one agent's line is never typed into another; coming home sends them up the stream only after any batch still on
the relay has answered, so nothing overtakes it; Done sends what is held in
one last write. The unsent text is drawn under the grid as it is typed
(`showPending`), with what it waits for. The pane fills its full-screen cover under one
slim bar (Close, face, name, state, menu); where the agent asks something one
line more says so (`TerminalStrip.needsPress`) and its **Answer** closes the
terminal onto the sheet. An older Mac
(`terminal_stream_supported` absent) gets one sentence and no emulator.

**Away, the terminal says only what has arrived.** `AwayTerminalFeed`
(`AwayRules.swift`, pure) is the one source of the away state: *connecting*
("Connecting to your Mac. Away from home this can take
half a minute." under the grid) until the first frame, *live* only after one,
and *lost* with a reason. Lost: at once when the Mac answers that there is
nothing to show; after one failed read while nothing has arrived; after two in
a row once live; after `AwayRules.terminalStall` (20 s) with nothing since the
pane opened or `terminalLiveStall` (45 s, above one read's worst case) since
the last frame, with the last reason or "Your Mac has not answered yet.". A
lost pane with no words centres *The connection to the terminal was lost*,
why and **Reconnect** over the grid; with words on screen they stay and the
notice goes under them. The loop goes on by itself; Reconnect only asks now
(`Coordinator.askAgain()` claims the sink again and calls
`PhoneClient.askTerminalAgain`, which also asks a Mac that once said 404
again) and never resets the emulator. The read reports its failures on
`onTerminalTrouble` under the same sink claim; a cut-short read says nothing.
At home the stream's
reconnect and its words are unchanged. Pinned by `test_phone_away_connect.py`,
`test_phone_terminal.py` and `AwayTerminalStateTests`.

**The raw terminal swipes between terminals.** The bar above the full-screen
terminal (`TerminalPagesHeader`, in `TerminalsView.swift`) holds Close, the
shown agent's face, name and state with "n of m" where there are several, and
a menu of the other terminals, the two text sizes and Reconnect. The order is
`TerminalSwitcher.entries(client.snapshot)`. A sideways swipe on the bar
(leftward is next, no wrap; `AgentSheetSwipe.direction`'s threshold, a
`.simultaneousGesture` on the bar alone), the menu and VoiceOver's step on the
one "terminal <name>, n of m" heading all call
`AgentDetailView.showTerminal`, which changes the terminal **in place**: the
cover stays up, the emulator re-attaches to the other session on the one
watched stream and no neighbour emulator is mounted. The terminal screen below
is a sibling of the bar, so its own scrolling and selection are untouched.
Everything above the terminal follows the shown agent (`agent`, `rowPresent`
and `liveCategory` read `shownSession`). Paging is refused while a confirmed
Stop, Close or Delete settles. When the cover comes down, Close on a terminal
swiped to lands on that agent's own rung (`TerminalPages.rungAfterCover`,
swapped after the cover has gone, never while it is up). The rules are
`TerminalPages` (`TerminalPagesTests`).

**A picture an agent names opens in a sheet.** `ImageLinks.paths` finds each picture path in an agent's message (a bare name right after a path takes that folder; web addresses and hidden folders never match; at most twelve) and `ConversationImageChips` draws them as chips under the message, outside its combined accessibility element. A tap opens **that one picture** in its own sheet (`PicturePopup`, `.picturePopup` on `ConversationScreen` and `HelperConversationPane`) presented over the conversation, never a rung on the sheet trail — a rung replaced the agent screen, which came back rebuilt at the top — so Close or a drag down returns to the same tab at the same scroll position; and only a tapped picture is ever asked of the Mac, which serves it only from Dark Army's own checkout or an onboarded project, never Documents, Desktop or elsewhere at home (the sealed `image` read, `docs/sealed-reads-contract.md`) — no prefetch, no neighbours, no filmstrip. The sheet draws it with pinch and double-tap zoom (`ZoomablePicture`, a `UIScrollView`, so a GIF still moves), the Mac's facts about the file and what was shrunk, and offers **no way to save it**: no Share, no Photos. The phone's only copy is `ImageMemo` — memory only, never disk, sixteen at most, each dropped a day after it arrived (pruned on every applied state) and all of them with the pairing.

**A picture the person sent is drawn above their words** (22 Dec 2026).
`SentPictures.split`, the Mac's rule byte for byte (`docs/comm-composer.md`),
takes the paths out of the message; `ChatPersonMessage` and the agent's
chat draw the pictures as 104 pt tiles above the bubble, and no
bubble when no words are left. A sent picture carries no path and no file
name, seen or spoken: the tile, the full-screen sheet (`PicturePick.sent`) and
VoiceOver say *a picture you sent*. A picture the Mac no longer holds reads
*This picture is no longer on the Mac*. A picture an agent names keeps its
name and the rule above. Pinned by `ChatPicturesTests`.

**And it is the one named exception to two rules above.** The terminal
has its own text size — a grid of cells at the terminal's own size, not
prose that reflows — set in points from its bar's menu and
remembered (`@AppStorage("terminalFontSize")`), so `TerminalPane.swift` is
`TERMINAL_EXCEPTION` on `test_phone_accessibility.py`'s point-size sweep;
it still carries no `.lineLimit(`. And it speaks as **one element**
reading the emulator's non-blank rows off SwiftTerm's own buffer
(`getLine(row:)`), because a screen reader would otherwise read a TUI as
hundreds of fragments; the two sizes are named entries of that menu. **The
width has one owner at a time**: while the Mac's panel pane is showing
that terminal the Mac decides and the phone's size frames are ignored;
once it is not, the phone's screen decides (`terminal_phone_resize`,
`_panel_focused_sessions()`), and the pane coming back takes the width
back without restating it. **Away the size rides the check-in**: the
pane keeps `PhoneClient.terminalPhoneSize` current while it polls, the
poll quotes it as `cols` / `rows` on the sealed `terminal` read, the Mac
applies it through the same `terminal_phone_resize` (never the panel's
unconditional resize), and a size that took answers a `painted` frame
whatever cursor was quoted — the ring's earlier bytes were drawn for the
old width. Until 21 Sep 2026 the away pty kept the Mac's width and every
check-in replayed output laid out for a screen three times wider than the
phone's, which the emulator wrapped into an unreadable smear. The cost: after the panel hides, the phone's
next size may be ignored for up to `FRONTMOST_TRUST_SECONDS` (15 s).
Pinned by `host/tests/test_phone_terminal.py` and
`test_phone_terminal_stream_drift.py`.

## The Menu tab's Accounts page

There is no Accounts page: the accounts are on **Your Mac** (*Your Mac*,
below) and the word `accounts` lands there. `AccountsCard` is drawn where the
Mac publishes the `accounts` section with its switch on
(`AccountsScreen.listed`): Automatic, Main, then each account, the chosen one
ticked and spoken as selected, each account with its state word as a tag, the
Mac's `reading_line`, a `LookProgressBar` of its five-hour share (no reading,
no bar) and its sessions line. With one account it says there is nothing to
choose. `AccountDials`, under **Advanced**, holds the two switch points (the
section's own `five_hour_choices` / `seven_day_choices`) and the hand-off
switch, where more than Main is registered (`published`). Every word is the
Mac's (`accounts_section`), drawn verbatim. A press posts
`set_launch_account_choice`, `set_account_thresholds` or
`set_account_handoff` and the control holds its value until a snapshot carries
it (`PhoneClient.beginSettlingPreference`); a Mac's refusal stands under the
pressed row until it is pressed again. It never shows or sends a folder, an
email or a reset clock, and there is no "Hand off now" on the phone. A row
that a hand-off touched draws the Mac's `handoff_line` under its
`originLine`. Tests: `AccountsRulesTests`, `DecodeToleranceTests`,
`test_phone_accounts.py`.

## The card screen says which account ran it

The Mac's card window says which Claude account a card's work ran on ("Ran on
account Work"); the phone's card screen says it in the same words. The
daemon's `account_line` (`launch_accounts.card_line`, emitted by
`_decorate_card_for_snapshot`) is decoded as `BoardCard.accountLine` with the
tolerant `c.value(.accountLine, "")` and drawn verbatim by `statusSection`
directly after the cost-and-time line: faint, wrapping, no `.lineLimit`. The
phone never composes the sentence from `run_account`. Absent or empty means
nothing to draw (a Main run, a card from before accounts, an older Mac), so
the line needs no `*_supported` marker. It is read-only: no verb, no press,
and the choice stays on Your Mac. The board line deliberately does not
carry it. The label is the only account fact that reaches the phone, never a
folder, an email or a sign-in. Tests: `DecodeToleranceTests`,
`test_phone_card_account_line.py`, `test_launch_accounts.py`.

## The card screen says how much the change can hurt

A finished card's run is labelled **docs**, **ordinary** or **sensitive** by the
daemon (`change_risk.py`, contract: `docs/card-worktrees.md`, *How much a
finished card's change can hurt*). The card screen draws it as `BoardCard.changeRisk`,
decoded with the tolerant `c.value(.changeRisk, "")`, through `ChangeRiskLabel.text`
(byte-equal with the Mac's, in `RunHealth.swift`): the word first, amber on
sensitive, wrapping, directly under the run-health line in `statusSection`. The
board line carries `ChangeRiskLabel.word` directly after REVIEW. The run-health line may
end `failed N, mostly …` (`RunHealth.failedCalls` / `failedKind`, decoded with
`c.maybe` / `c.value`, no new marker); absent or 0 draws nothing. The phone
never classifies a path. Absent or an unknown value draws nothing, so the line
needs no `*_supported` marker; it is read-only and `CardActionWeight` never
names it. Tests: `DecodeToleranceTests`,
`test_change_risk.py`.

## The card screen says whether the run kept the procedure

A finished Claude card's work record carries one more quiet line, the Mac
daemon's sentence about which of the three CLAUDE.md procedure rules the run
kept (`procedure_check.words`, contract: `docs/card-worktrees.md`, *Did the run
keep the procedure*). The phone decodes `WorkRecord.procedureWords` with the
tolerant `c.value(.procedureWords, "")` and draws it verbatim under the partner
line in `WorkRecordView`, `Theme.mono(12)` / `Theme.dim`, only when it is not
empty; it composes no wording, and a Codex or Grok run or an older Mac draws
nothing. It rides the existing sealed `work_record` kind: no new action.
Tests: `DecodeToleranceTests`, `test_phone_work_record.py`.

## The card screen says a card runs with a partner

The card screen draws one read-only line, "Runs with a partner", beside the
model line when the Mac's `with_partner` switch is on, decoded as
`BoardCard.withPartner` (`c.value(.withPartner, "") == "1"`, absent is off). It
has no control and no write path: the sealed doors refuse a `board_update` or
`board_create` carrying `with_partner` (`ApiServer.PARTNER_MAC_ONLY`). The
record's `partner_words` is drawn verbatim under `shuntWords`, only where
`partner_handoffs` is above zero. Tests: `test_phone_work_record.py`,
`test_api_server.py -k partner`.

## The Menu gathers the sections that have no tab

It lists **Your Mac**, which holds the accounts (*Your Mac*).

The Menu has no Review and no Worktrees tile. A `review_picks` Needs you entry opens the run's agent sheet (or nothing, when its terminal is not in the fleet) and posts nothing (`docs/review-runs.md`). The words `review` and `worktrees` still arrive in links and buzzes; `PhoneTab.retired` lands them on the Dashboard and the Board tab, never on a Menu page (`test_phone_menu.py`); `needs` — an old draft, a saved place, `bobphone://needs` — lands on the Dashboard too.

**The Dashboard is the first tab** (`DashboardView.swift`; a fresh launch
opens it, `PhoneTab.launch`), and it is one column: a headline, what waits,
who is working, the limits and the Mac (*The answer comes first*, below). The
Board's project strip is pinned on top (28 Dec 2026, reversing an assumption of
22 Dec that took it off), counting live agents: the road and **Working now**
follow the choice (`DashboardView.rows`; under a project, no Lead Agents),
while the asks, the decisions, the limits and the Mac never do, so a waiting
agent is never hidden. With a project chosen the page says "Across all
projects" under the headline and "The whole Mac, all projects" above the limits
and the Mac. The **full
Needs you list** is pushed on the Dashboard's own stack; a buzz or
`bobphone://needs` lands on the Dashboard with the first ask at its top. It
decides nothing itself (`DashboardRules`, `AskRules`) and the limits row
opens the usage sheet over its own tab (`PhoneRouter.openUsage(on:)`). The
Mac row opens **Your Mac** (*Your Mac*), whose first card pushes
`MacNowView`, "What your Mac is doing": the machine's figures, the resources
and the local model. The phone draws no ring in its top bar; the composer's figures
stay Main's (`ComposerUsageRule.isMainAccount`;
`docs/transport-contract.md`, *Usage bars name their account, never its
email*), and the widgets show the limit of the account in use
(`WidgetUsageRule`: among the Claude accounts with a fresh reading, the one
with most sessions, then the one marked next, then Main; its five-hour
figure, else its week, said as such; its name beside the figure when the Mac
has more than one Claude account; with nothing fresh, "Limits not read yet"
and no bar; Main alone, with no Claude
figure and no session, counts as no Claude account and another provider
leads). With two Claude accounts connected the usage sheet lists each
account's bars, every line ending with the account's name
(`UsageChipText.accountCaption`, byte-equal with the panel's) — never an
email, which the phone is never sent.

## The answer comes first

The first thing on the Dashboard is the oldest ask, answerable where it is
read (`AskCards.swift`, `AskRules.swift`, `AskPress.swift`).

- **Shapes** (`AskRules.shape`): a permission the Mac marks answerable draws
  **Deny** (plain, left) and **Allow** (filled, right); an unanswerable one
  says the Mac's `answer_note`; a single-choice question draws its options;
  several questions or several picks are a card in Needs you with **Answer N
  questions** / **Choose answers**, which opens the agent, and a row on the
  Dashboard; free text is a row. A question parked on a card with two or more
  choices is `.pickOne` too (below). Every other kind is a row.
- **A parked question is answered where it is listed.** `.decision` draws the
  same question card: the card's title and project, the choices' short
  question, the choices with the first recommended, *Something else…* (opens
  the card with its answer box open, `AskPress.answerRequest`) and under it
  **Read all of it** where words were left out, else **Open the card**. It is
  a row where the card has no choices, the Mac takes no answer
  (`decision_answer_writable`) or the card's own session is stopped on a
  permission or a pop-up question; those come first, as on the card screen.
  The hold is the card screen's own (`CardPress.id(.answer, card:)`), so a
  press here and one there are the same press, and a second card press sends
  the first. A risky question asks "Send this answer?" first. The write is
  `board_decision_answer` with the question the buttons were drawn from: a
  changed or answered one sends nothing and says so. An accepted answer reads
  as sent for 15 seconds, then the buttons may return. A line about it stays
  under the question it was said with, and the Mac's refusal is drawn under
  the first question it is seen with, the replacement included. A held notification
  never draws it: it keeps opening the agent.
- **One sender.** `AskPress` is the only writer of an answer, a verdict or a
  dismissal from these two pages; the agent sheet's `AnswerBox` posts its
  own. A press is held five seconds (`VerdictHold`, keyed by request id and
  shared with Comm, so a verdict pressed on any surface is one verdict) and
  only then written to the queue, synchronously, so leaving the app flushes
  it before the lock. Undo drops it unsent. An ask answered elsewhere drops
  its hold. A refusal shows the Mac's words on the card and frees it.
- **Face ID** is taken at the press when the phone is away, on these two
  pages, the held notification and Comm's permission card; the agent screen's
  Allow and Deny still ask when their hold ends (step 4). Leaving the app,
  `RemoteAuth.passedAtLeaving` keeps the pass for a held press that goes
  through `enqueue`; `enqueueHeld` needs none.
- **The Dashboard's road** stands under the asks: where work waits, top to
  bottom, of the chosen project or of all; a stage opens `RoadStageSheet`, which opens cards and the Board and
  sends nothing (`docs/fleet-map-contract.md`, *The road*).
- **The Dashboard** shows the pressed asks, the lead ask's card, then up to
  five rows and "All in Needs you"; with nothing waiting it offers the
  finished cards to decide on. While the Mac is silent the last picture is
  dimmed, with what is being retried and **Try now**. Which silence it is comes
  from the status, never from a left-over error (`MacSilence`): a try that
  failed gives its own reason under "Your Mac is not answering"; with nothing
  failed the headline is "Your Mac is slow to answer" and the card says the
  answer is taking longer than usual. Needs you says the same with the same
  card, on the list and on the empty page, and a silent Mac is never "All
  clear". Needs you learns what time alone changes (the silence, a taken
  answer's buttons, an old refusal) from a 5 s watch behind its list, never
  from a clock around it (`docs/machine-load.md`, *Rules that keep Dark Army
  quick*). Both pages count what they draw
  (`AskPress.waitingCount`): an entry a Dismiss hides is not counted.
- **A held notification** (Catch up) whose ask is a permission or a single
  question draws that card at once, its buttons off and "Getting the
  latest…" under the name until the first try ends; a failed try says "This
  notification did not load", offers **Try again** and turns the buttons on.
  An answer held there keeps the card until its Undo lapses. Any other ask
  keeps the held agent view.

**Five tabs** (the redesign, step 2): **Dashboard** (first; badged
`needsYouCount`), **Chief** (a briefcase), **Board**, **Agents** (`FleetView`,
`PhoneTab.fleet`) and **Search**. On iOS 26 and later they are `Tab(value:)`
with Search in the search role, its field up on selection; before that they are
`.tabItem`s with Search last (`liquidTabs` / `classicTabs`, one page builder
each). The Map is the Menu's page alone. `menu` and `comm` stay readable and are never tab items. The tab bar is
the system's glass, and solid by `LookRules.solid`. The floating bar of iOS 26
and later does not draw its toolbar background, so solid is made two ways:
`signalTabBarBackground` on the `TabView` (older systems) and
`signalTabBarGround` on each page builder, which lays `bar` over the page's
bottom safe area under the system's bar, keyboard excluded, taking no press
(`testTheSolidTabBarHidesTheListUnderIt`). The one around the `TabView`
branches on the system alone, never on a setting: a flip there built the tabs
anew, and with a search open that crashed UIKit
(`testALockWhileTypingInSearch`). A fresh launch, or a saved
place naming an unknown tab, lands on Dashboard. Pinned by
`test_phone_tabs_and_search.py` and `test_phone_menu.py`.

### Where a word lands

`PhoneLanding` (Foundation only) is the one table every link, widget,
notification, saved place and banked draft goes through; `ContentView` applies
it behind the face check.

| Word | Lands on |
|---|---|
| `dashboard`, `needs`, `review` | Dashboard |
| `chief`, `board`, `search` | that tab; `worktrees` the Board |
| `compose` | the new idea's sheet over the Board |
| `fleet` | the Agents tab |
| `catchup` | the Agents tab with Catch up pushed |
| `terminals` | the Agents tab, showing only agents with a terminal |
| `usage` | the Dashboard, its usage sheet open |
| `board?stage=prep\|backlog\|active\|done` | the Board on that stage; an unknown word just the Board |
| `board?card=<id>` | that card's sheet over the Board |
| `menu` | the Menu over the Dashboard |
| `comm` | the Agents tab with the leads' chat pushed |
| `accounts`, `rebuild` | Your Mac, over the tab in front |
| `maintenance`, `flags` | Your Mac, with Night maintenance or Advanced pushed |
| a Menu section | that page of the Menu, over the tab in front |

A `card` is held as a link's agent is: in memory, behind the face check, tried
again at each picture until the Mac has answered after the link, and dropped
after a minute, on another tab or under an open sheet; the Board is then in
front. While the Done archive or the left-out cards are still being read
(`cardsStillLoading`) an answer does not end it, and it is tried again as the
board's cards arrive. A link only navigates.

`PhoneLanding.moved` answers those four for links and for saved places, so a
page saved by an older build lands the same way; a place written here saves
`yourMac`, which an older build opens as the Menu.

A saved place with `tab: "menu"` opens the Menu over its `menuHost`; a section
`fleet` there opens the Agents tab, a section `comm` the Agents tab with the
leads' chat pushed, a section `terminals` Agents with that filter on, a section
`catchup` Agents with Catch up pushed (a place an older build saved with Catch
up as its first sheet lands the same way), and `push: "profile"` opens Settings. A
draft stamped with a tab that has no root (`menu`, `comm`, `search`) reopens on
the Dashboard (`composerTab`). Any link closes an open Menu.

### The top bar

`PhoneTopBar`, one modifier over the shared `LookTopBar`, stands on Dashboard,
Chief, Board, Agents and the Menu page: the **mask** (opens or closes the
Menu), one **label** and a **plus**. It holds that page's new-idea sheet and
Needs you push, and a paused-project entry pushes the project screen on the page
showing the list (under the Menu the Needs you list pushes from
its own page: a page underneath cannot). The label's order is `PillRule`'s: not paired, then
not answering (with the
picture's age), needs you, not sent, away, all clear; before the first picture
it says `Connecting…`, never that the Mac is silent. A press counts as not
sent when it was refused, is a waiting card, or has been in play more than 15
seconds.

- Needs you and All clear push the Needs you list.
- Not sent opens a half-height sheet: the queue rows with Retry and
  Discard, and the cards waiting for the Mac. Its words follow the state:
  waiting presses go out by themselves; refused and given-up ones are counted
  too but are said not to be sent again; emptied while open, it says *Nothing
  left to send*. **Discard** on a press asks nothing. **Discard all** stands
  below the list while more than one press has stopped, takes those and leaves
  presses still on their way and any that holds typed words
  (`ReceiptLedger.holdsWords`): *Messages you typed stay.* **Undo**, in the same place, puts the last
  discard back as it was until the sheet closes. All three touch the phone's
  own list only; an idea's Discard still asks, because it holds words. A press
  that went out and was never answered reads *NO ANSWER*, never *SENT*.
- Away, Connecting and not answering hang a panel over the page: one sentence
  (the Mac's or the relay's own words where there are some; a silent Mac is
  titled and worded by `MacSilence`, as the Dashboard is), when it was last
  heard, the `AwaySpan` line, how many presses wait, and **Check again**.
  Where the last check-in reached nothing and something at the home address
  refused the phone without proof (`client.doorRefuses`), a connecting or
  silent panel adds `DoorRefusal.words` (once, when it is already the reason)
  and a plain **Connect again** under **Check again**, which asks first
  (*A lost pairing*). The connecting page does the same under **Try again**.
- The plus hides when `away.canAct` is false; while the Mac is not answering a
  refresh button takes its place. A lost pairing is said once on a
  half-height sheet over whatever is in front (`UnpairedSheet`, *Outside the
  app*); only the Mac's proof puts it there, so the label says `Not paired`
  for nothing else, with no plus, and its panel shows the
  broken-link icon, **Connect again**, no line about waiting presses and no
  **Check again**.

The bar's height never follows the link, so the page never moves. Its fade
hangs `LookTopBar.fadeTail` below it, and `.lookBars` starts every page that
far down, so the fade never lies on the first line.

### The Menu

The Menu (`MenuView.swift`, rows from `MenuRules`) is the page behind the
mask, pushed on the tab in front, one at a time: the headline and three
groups of rows, each with a line about its state. The mask in its bar is
ringed and spoken "Close the Menu".

| Group | Row | Line, and what it says without a number |
|---|---|---|
| 1 | Library | "1 plan waits for approval" / "Plans, reports and notes" |
| 1 | Goals | "1 running" / "Long work, step by step" |
| 1 | Checks for you | "2 open" / "Things only you can check" |
| 1 | Magpie | "Last link sent 13:03" (an older day by its date) / "Send a link or ask" |
| 2 | History | "23 cards this week" / "What the work took" |
| 2 | Ideas to borrow | "Ideas from articles you shared" |
| 2 | Map | its own line |
| 3 | Your Mac | "Connected", "Away, connected", "As of 12 min ago" or "Rebuilding" |
| 3 | Settings | "1 alert to look at", else "Connection, look, access" |

The Menu asks the Mac for nothing: the numbers are what the phone already
holds, and one it does not hold reads as the fixed words, never zero.
**A row the Mac does not light is hidden, never dimmed**, and a group with no
rows is not drawn; Map also leaves by itself once
`PhoneLanding.link` stops opening a Menu page for its word. A link naming a
hidden page still lands on it, and it says what the Mac lacks on one page for
all (`FetchedNotYet`). Settings is `ProfileView` (*Settings*).

### Settings

`ProfileView`, in the new look with its own bar and titled **Settings**: a
short list with the connection on top. `SettingsRules` (Foundation only) owns
its words.

- **The connection card**: "Connected to your Mac", "Your Mac is not
  answering" or "Not paired", with the most serious fact only — an old
  pairing key, presses not sent, then the away window. A press opens
  **Connection details**: the phone's name; the Mac's address, spares and
  device id; the old-key warning; the away window, live line and relay pass
  as a word; status, last error and last heard; the presses not sent; link
  timing. Never a key, a pass or a channel id. Your Mac's Diagnostics opens
  the same page.
- **Notifications** ("On", "Off in the iPhone's settings", or *Turn on
  notifications* while iOS has not been asked), **Look** (*Solid bars*,
  `look.classic`, applied at once; text size, contrast and motion follow the
  iPhone), **Face ID** (a fact, no switch), **Access log** (where
  `board.accessLogSupported`; its line is the open alerts, and never "No open
  alerts" before the Mac has said) and **Access for a bot** (where the Mac
  publishes one).
- **Advanced**: *Key on this phone* and *Widget* (the earliest refresh and
  what the tile is fed). The key is never shown back, only its last four
  characters; a save that fails keeps the old key and what was typed; *Remove
  the key…* asks once.
- **About**: the version, the design system and **New look**.
- **Forget this Mac…** is the last row and, while paired, the only call of
  `onForget` (the top bar's *connect again* also calls it once the phone is
  already unpaired, and after its own confirmation when something refuses the
  phone without proof). Every
  question that cannot be taken back, this one included, is one `lookAsk`
  sheet with the destructive button and a filled button that keeps things.

**Access log** (`AccessLogView`): the open alerts first, each with **That was
me**, then every refusal under its day, newest first. An answer takes Face ID
at the tap when away, waits five seconds with Undo on `VerdictHold.answers`
under `alert:<id>`, so two wait side by side, and leaves through
`enqueueHeld` (`access_alert_ack`, counted as `access_alert` when taken
back). The card stays until the Mac drops the alert
(`ReceiptEffect.alertGone`) and says what the press's record says, a refusal
in the Mac's words. The Mac publishes only the newest open alerts, so an alert
missing before the send never drops the press; a stopped or refused record
closes done once the Mac has dropped the alert, read only off a list that is
not full (under `access_log.MAX_PUBLISHED_ALERTS`, 8) and never for a press
made against another pairing. The page builds as it is
scrolled, and no drawn word breaks at a hyphen. A read that fails, a log the Mac cannot open and an older
Mac each say so on the page.

### Your Mac

`YourMacView`, from the Menu's row and the Dashboard's Mac row, in the new
look with its own bar:

- **The connection**: "Connected", "Away, connected" or "Not answering", with
  the Mac's facts and "away access on" under it; not answering, only "Last
  heard 12 min ago" (`YourMacRules`). A press opens `MacNowView`.
- **Accounts** (*The Menu tab's Accounts page*).
- **Dark Army on this Mac**: *Rebuild and restart*, *Night maintenance* (a row
  that opens its page and, beside it, a separate master switch) and
  **Advanced**: the projects' flags (read-only, a press opens one flag's half
  sheet) and the account switch points. **Diagnostics** holds *Connection
  details* and the **Access log** (*Settings*).

### Search

`SearchView` over `SearchRules`: one field over cards, agents, plans and
reports, with four chips (Everything, Waiting for me, Mine, This week). Each
group shows eight rows, then *Show all N*; nothing is searched before a word
is typed, and a long group is built as it is scrolled; a plan or report held
from before draws first, then a fresh read; a report's text is searched from three
characters after a pause, only where the Mac supports it. A failed read says so
in its own group with Retry. A card names its column as the Board does, Queue
included (`SearchRules.column`). Nothing on the phone
stores or counts the typed words; from three characters they also go, sealed,
to the Mac as `q` on `scout_reports` and are kept in memory as that read's memo
key. The project choice does not narrow the search.

**Feature flags are under Your Mac, Advanced** (`FlagRows`); `bobphone://flags`
lands there. It reads `client.snapshot.flags`, which the check-in already
carries, and pulling the page asks `client.refreshNow()`. Each flag is its key,
`FlagsScreen.countLine` and a tag On, Off or "On in 2 of 5"; a press opens a
half sheet with its summary, notes and one card per project with the daemon's
own `on` and `why`, verbatim (`FlagsScreen.places`; the phone computes no flag
state). An unavailable store shows its reason in place of the list, and an
older Mac with no section says it has none yet. It is read-only: no verb, no
timer, no `client.clock`. Pinned by
`host/tests/test_phone_flags_screen.py`; the rule is `docs/feature-flags.md`.

**Rebuild and restart is a row on Your Mac** (`RebuildRow`). Its button is
drawn once the Mac's `rebuild` section says `available` and the phone is home
or the board says `rebuild_away_supported` (`RebuildRules.offered`); the verb
`rebuild_app` is on both of the Mac's lists (`docs/transport-contract.md`) and
away rides the lease and the app's Face ID unlock. Where it is not offered
there is no button and the row says why. The button asks one question
(`lookAsk`, "Rebuild and restart Dark Army?", `RebuildRules.ask`: what it
builds, how long the Mac is gone, how many agents keep working, and away
`awayArmedWarning`); only *Rebuild and restart* sends, once, through
`client.post` — never `enqueue`, and a lost reply is never replayed
(`ReceiptLedger.neverReplayed`; a person's RETRY sends once), so a rebuild is
never banked and fired on the phone's clock. A confirm that can no longer go (the link dropped, or
the Mac stopped offering it) sends nothing and says so on the row. Steps opened
on a run this screen did not press are measured from the Mac's start stamp
(`RebuildRules.since`); one already restarting carries none, so there Back
waits for the restart alone. After the Mac accepts it, a half
sheet shows four steps (`RebuildRules.steps`: Asked your Mac, Building,
Restarting, Back), each ticked only on what the Mac sent, and Back only when
`lastFinishedAt >= pressedAt`; closing it stops nothing and a tap on the row
opens it again while the rebuild runs. A refusal opens no sheet: the Mac's
words stand on the row. `RebuildRules.line` owns the state words: a dropped
link after a press (or a held picture still saying `rebuilding`) reads
"Restarting — waiting for the Mac", "Rebuilt at HH:MM" only for this press,
and a failure is the Mac's own words. An agent whose row says
`rebuild_offered` (its report's `dark-army-next` marker,
`docs/session-state-contract.md`) draws `rebuildBox` on its screen with the
two-press arm (`Arm.Slot.rebuild`). Pinned by `RebuildRulesTests.swift` and
`test_phone_your_mac.py`.

**Spend today opens Costs.** Where the Mac sends `spend`, the Dashboard has a
row between the limits and the Mac, "Spend today, $1,015" over "List prices,
not money charged" (or "Still counting"), and Limits shows the same figure.
Against a Mac that publishes `costs_supported` either opens `CostsView`: Today
/ 24 hours / 7 days, the total, the roles, a pushed page per role and one per
card or terminal with *By step* and *By helper*, *Open card*, and each
account's limit bars with no dollar amount. It reads the sealed `costs` kind on
appear, on a change of range and on a pull, never on the poll, the background
refresh or a widget. An older Mac sends neither: no row without `spend`, a
plain line without `costs_supported`. Words and models are `CostBreakdown`,
byte-pinned with the Mac.

**History is one page under one choice of time.** Against a Mac that
publishes `history_week_supported` the Menu's History tile is lit
(`MenuSection.lit(…, historyWeek:)`) and pushes `HistoryWeekView`
(`.navigationTitle("history")`, its own top bar); an older Mac hides the tile
and keeps the page that says so. Week / Month / 3 months (`Insights.ranges`,
opening on Month, `phone_history_range_changed` on a change) sit on top, and
the choice changes the whole page; a Mac without `history_insights_supported`
gets the week alone, with no choice. **Week** draws one sentence
(`.privacySensitive()`; "not priced", never $0.00, where no card had a price),
the busiest day or days in words, the "some cards were left out" and
partial-read cautions, seven bars (the busiest filled; rows at an
accessibility size; each spoken in full), the busiest day's cards by name (the
latest day with cards where no day had a price), the costliest cards, *How
this is counted* (provider split, reported dollars beside and never added,
unpriced, average and usual day, and every part of an average card's time;
Month and 3 months have the parts alone) and Claude's limit chart where the Mac sent
`limits` (`LimitPressure`, one spoken element). **Month** and **3 months**
draw the Mac's headline, sub and daily trend. Every time then shows the Mac's
three figures, the slowest part (the longest segment; no line where the Mac
sent none, and it pushes Where time went where the Mac serves it), *Who did
the work*, and What to do next, whose one button is **Open the board** (it
merges nothing, `phone_history_finding_pressed`). A bar opens a half sheet of
that day: total, then name, project, provider, runs, phases and cost; a card pressed there closes the
sheet and opens through the sheet router. A card's title is looked up by its
exact id (`HistoryRules.names`) on the board the phone holds and, for one not
there, in the whole finished column, which History reads for itself page by
page through the same sealed `done` read (`PhoneClient.finishedCards`, never
spliced into the board, never from the poll). "No longer on the board" is said
only when every page was read; until then, or when a read failed, the row says
"Name not on this phone yet". Either has its cost and no arrow. One read, whole
or short, stands until the Done column or the week's cards change, then it is
read again even with every name found, so a deleted card loses its name; a pull
or Try again always reads. The two report
rows stand while the figures load or after they fail. The arithmetic is `LedgerWeek` and the words are
`Insights`, both byte-pinned with the Mac (`test_ledger_week.py`,
`test_insights_pin.py`), and neither sealed read is widened
(`docs/sealed-reads-contract.md`): `history_week` and `history_insights`,
asked on appear, pull, re-read while shown and (insights) a change of time,
never by the poll, the background refresh or the widget, held for the life of
the screen. An answer for a time no longer chosen is dropped; a half that did
not load says so and keeps the other, and only when neither loaded does the
page read "History did not load". Read-only. Pinned by
`test_phone_history_week.py`, `test_phone_history_magpie.py` and
`HistoryRulesTests.swift`. The usage sheet keeps its two report rows, each
also saying "Open in History".

**Manual checks open from the Menu's Checks for you row.** Against a Mac
that publishes `manual_checks_supported` the row is shown
(`MenuSection.lit(scoutReports:manualChecks:)`) and pushes
`ManualChecksView`, a page titled **Checks for you** on the shared top bar.
It asks the sealed `manual_checks` read once, unfiltered, and groups on the
phone (`ManualCheckPages`, Foundation only), so a count and its list cannot
disagree: **Open**, **Passed** and **Failed** as segments with their numbers,
opening on Open, and under Open a fold, *Never checked (n)*, with the checks a
merge settled with nobody looking and the files out of shape, each with its
problem. A row is the check, then `project · steps · age`, the number of
steps only where the preview was not cut (under 400 characters); a truncated
answer says older checks are on the Mac. The magnifier opens a search line:
a search asks the Mac (title, steps, outcome) after a 300 ms pause, covers
every group, names the group on each hit and drops a stale reply. Not loaded
draws the Mac's reason with *Try again*, never "no checks" and never zeros. A
pull reads again; nothing is read on the poll. A row opens **one check**
(`ManualCheckReaderView`, which keeps the tapped entry, so a reload never
swaps or empties it): why it is by hand, then the steps as rows to tick
(`CardCheckSteps`; the ticks send nothing), the whole file behind the "…"
menu. The bar is **Failed…** in the destructive colour, which asks *What went
wrong?* and sends it as the note (400 characters), and **Passed**, filled;
*Passed with a note…* is in the menu while nothing is held, queued or
recorded. A check file that did not load, with a preview that was cut, says
the steps are cut off and offers *Try again*. Both are held five seconds with Undo
(`CardPress.hold`) and queued (`client.enqueueHeld`, `board_manual_outcome`,
the path as scope; the unsent list calls it "Record a check" and names the
check's folder). Until the
receipt is done the bar shows the queue's word and *Not recorded yet*; then
the verdict, and the list is read again. A refusal shows the Mac's words and
puts the typed reason back from the receipt. A settled check says how and
when; a Mac without `manual_outcome_writable` says to record it there and
draws no buttons. The words and
the order are `ManualCheckRules`, byte-pinned with the Mac's Checks window
(`test_phone_manual_checks.py`; the screens in a window are
`DecideFlowTests.swift`, the source rules `test_phone_decide_bars.py`).
**On the card screen** a card flagged with a
check file draws the file under its steps off the on-open `card` read's
`manual_check` (`reportSection`'s branches) and the same armed Passed /
Failed (`PhoneCardAck.showsManualOutcome`); Mark checked is hidden there
(`showsManualClear` requires an empty `manualCheckPath`) and stays for a
card flagged with steps alone.

**Goals open from the Menu's Goals row.** Against a Mac that publishes
`autopilot_supported`, `AutopilotView` lists every goal (running and waiting
first, finished last), a paused one with **Go on** held with Undo. The pages behind the
rows' days and budget words are read again on a pull and when a goal's state or
done count changes. A goal
pushes `AutopilotGoalView`, which draws the one goal page, `GoalPageBody`
(also on a goal card's screen and on its pilot's agent screen; a step whose card
the board does not list says "That card is not on the board right now.", and a
page read for the list is drawn at once, then read again): how far it
is, Needs you, Now, Next, Done folded, Trouble with **Fix with an agent**
asked once, and Done when; its bar offers **Pause** (the card back to
Backlog, held with Undo) and Message. The words are the Mac's
(`AutopilotModels.swift`, a copy of the panel's); the read is the sealed
`autopilot` kind (`goal` in the body), re-read while the page shows, never on
the poll. No path, token or raw rubric reaches the phone.

**Ideas to borrow opens from the Menu** against a Mac that publishes
`scouting_supported` (`ScoutingScreen`): the articles newest first, pending
ones "still being read", and a field for a link. An article is its own page:
ticked ideas, one bar, **Plan it / Plan both / Plan all N** held with Undo
(Face ID at the tap when away), then the reload's own count, "N cards are on
the board". **Delete chosen…** asks first. `scoutingAdd` and `scoutingPlan`
are never replayed. The tick rule is byte-pinned with the Mac; the read is
asked on appear, on pull and after its own writes, never on the poll:
`docs/scouting.md`. An older Mac gets the Library's Reports instead.

**Magpie is a Menu page with one field** (`MagpieScreen`, `MagpieEntry`): a whole `http(s)` link is sent, one dotted word that is not a whole link is held back with the reason, anything else is a question, and the line above the field says which before Send (a question says it uses Claude; it is capped at 2,000 characters; *Paste link* appears only while the field is empty and the clipboard holds a link, reads it at the press and takes only a web link; anything over the 2,000 says it is too long to send). Cancel empties the field, and the page opens on the newest answer. Recent sits above the questions and answers, and a source opens only where exactly one recent link has its title. Counted as `menu_magpie`. It is lit by the daemon's `magpie.supported` and only usable while `magpie.enabled` and `magpie.installed` are both true; otherwise the screen says which is missing. `magpie_add {url}` and `magpie_ask {question}` are on `LAN_ACTIONS`, `REMOTE_ACTIONS` and `BOT_NEVER_ACTIONS`, and refuse with `{"ok":false,"error","detail"}`: `magpie_off` 409, `magpie_missing` 409, `bad_link` 400, `bad_question` 400, `ask_busy` 409, `too_many` 429 (more than 30 sends in 10 minutes, or more than 20 asks in an hour), `enqueue_failed` 502. `magpie_ask` is never replayed (`Receipts.neverReplayed`); `magpie_add` follows the rule below. Both verbs answer 200 with an id (a remote action that is not 200 reads as failed); an ask's answer arrives on the `magpie` section (`running`, then `answered` or `failed`), so the screen asks for a refresh every 3 seconds while one runs. A send's state is `waiting` (still in Magpie's inbox), `queued`, `running`, `filed`, `failed` or `refused`; a send nobody picked up within two minutes reads `failed`. The answer is rebuilt on the Mac from Magpie's paragraphs with `[n]` markers (Magpie's own markdown ends in absolute links and is never sent; links, URLs and paths are stripped), capped at 8,000 characters; only the newest five asks carry their full body, older ones a 200-character preview. Sources carry a number and a title, never a path. A switched-off section carries no sends or asks, and the paired bot is never sent the section. The Mac's switch is Settings, Devices, *Magpie on the phone*; the daemon side is `docs/context-host.md`, *Magpie on the phone*.

**A link is queued at the tap and reaches Magpie once.** `magpie_add` takes an optional `send_id` (letters, digits, `-`, at most 64; anything else reads as absent) that the phone mints per tap. The Mac puts the row carrying it in its list before it runs Magpie, so a second copy of the same id is answered from the row and runs nothing (a failed row answers its failure again), counted by neither the rate limit nor `magpie_link_sent`. The section says `takes_send_id` and names `send_id` on each send. The phone queues the press like any other (`PhoneClient.enqueue`, scope `magpie:<send_id>`, so a second link goes at once; a declined Face ID keeps the field and says so), and where the section takes ids the record's effect is `.magpieSent`: landed when a row carries the id (a picture without the section, or switched off, proves nothing), and **only then may a lost reply be sent again**, still stopping at `replayWindow`. Against an older Mac it is never replayed.

**Recent is one list from three sources** (`MagpieRecent.rows`): this phone's records, the live section and the phone's own copy (`MagpieRecentStore`, `magpie-recent.json`, written `[.atomic, .completeFileProtection]` on each change and before each lock, read behind Face ID, stamped with the pairing and dropped on a change or un-pair; a background refresh writes nothing). The Mac keeps its last twenty sends across a restart too (`magpie-sends.json`; the asks are not kept). Rows merge on the send id, never the address. A press the Mac has not listed is drawn above the rest as Sending, or Failed with its reason; the Mac's row wins once a live answer names it, and the saved row wins over a restored, older picture. **No answer removes a row** — only the cap of twenty does. An unfinished send that an answer taken more than two minutes after it (or after the Mac accepted it) no longer lists reads "No word from the Mac on this one. Look in Magpie before you try again." — the clock alone, a stale picture or a suspended app never says so. An accepted press with no id (an older Mac) stays Sent until a Mac row for the same address, listed since the tap, replaces it; DISCARD on a press the Mac never took removes its row too. Every web link opens its page (http and https only). A Failed row offers **Try again**, a new press under a new id, until the same link has been sent again. The same link already on its way is not sent twice. The screen asks for a refresh on appear, then every ten seconds while a send has no end; before the first answer of a launch an empty list reads "Checking with the Mac…". What is typed and not sent is `magpieLink` in the saved place (below).

## The Library

The Menu's **Library** row (`LibraryView`) holds three parts, each shown only
where the Mac serves it: **Plans**, **Reports**, **Notes**. Its search button
opens the one Search tab, which also searches the reports' text. A
`bobphone://scouting` link (the "Scout report ready" buzz) opens it on
Reports. Pinned by `host/tests/test_phone_library.py`.

**Reports.** `ScoutReportsView`: newest first, each card titled with its
answer ("No clear answer yet" where it has none) over the question,
`project · day`. A pressed card pushes `ScoutReportReaderView`, which fetches
the text **on open** and never on the poll or `backgroundRefresh`: the
question, Answer, Why, and **Read the whole report** (`ReportTextView`,
`LookProse`). Its bar promotes a done scout (`board_promote`, where
`promote_supported`) or files a follow-up as a Prep card (`board_create`),
both held with Undo; no new action. The reads are the sealed `scout_reports` /
`scout_report` (`docs/sealed-reads-contract.md`), relay first when away. The
text search (three characters, 300 ms, `scout_reports_body_search_supported`,
`ScoutReportSearch.merge`) is the Search tab's.

**Notes.** The enrolled projects, the chosen one first; a row opens
`KnowledgeView`, *What agents should know*, read-only.

## A fetched page loads and fails one way

The terminal and the chat have their own loading and failing pages, with the
same words and Try again: *The terminal is a real emulator* and *The Comm tab
talks to Lead Agents*.

`FetchedPage` over `Fetched<V>` (`FetchedPage.swift`): placeholders while the
first read runs; a first failure says "<thing> did not load", why, and **Try
again** (which reads as loading until the reply); a later failure keeps the page and says from what time it is; an
empty answer is its own page. Against a Mac that does not serve the Library,
the ideas, the changes or the goals, `FetchedNotYet` says so ("Goals need a
newer Dark Army") with **Rebuild on your Mac** where offered. Held presses that are not a card's verb go
through `HeldPress` (Face ID at the tap when away, then Undo).

**Plans are the Library's first part.** Against a Mac that publishes
`plans_supported`, `PlansView` lists every enrolled project's plans: those
waiting for approval on top (`LibraryRules.waits`: in Backlog, planned, not
approved, started, queued, pilot-marked or blocked), three then **Show all**,
in the board's own order (where the Mac cut the list, a waiting plan it left out
is drawn from its card); then one group per project, the chosen one first,
each row with the card's state, its column or the day. A pressed row pushes
`PlanReaderView`, which fetches the text **on open** and never on the poll or
`backgroundRefresh`; a card the phone holds draws its button and bar. The
list and the body are the sealed `plans` / `plan` reads
(`docs/sealed-reads-contract.md`), relay first when away. Pinned by
`host/tests/test_phone_plans.py`.

## The Scout Agent and the Delivery Agent

Their two rows stand last among the Leads in Agents, the Delivery Agent's last,
open or not, and under *Waiting for you* while one asks (`FleetView.swift`,
`StandingAgent.swift`). The second line is his day (`mission.scout_line`) and the
slowest step of the work. Each opens its own page (27 Dec 2026): `CommView` with
`standing` set, pinned to that one conversation like the Chief Agent's tab, with
the message field and everything around it. No +, no rename, no Close. The
button in its top bar opens a sheet: **Scouting** (`ScoutingScreen`) or **How the work
flows** (`DeliveryStrip`). A card opened there closes the sheet first
(`PhoneSheetRouter.handOff`).

Over the field stands one quiet line, *You can write here. Going through the
Chief Agent is the better way.*, with **Ask the Chief Agent**, which goes to his
tab. It stops nothing.

A page with no conversation posts `delivery_open` or `scout_open`, once a visit
or on **Open**. `scout_open` from a phone moves no setting: his daily reading
starts at the desk (`docs/scout-agent.md`). Unsent words are kept per agent
(`ChatDrafts.ownPages`), not per tab; what stood on the Scout Agent's old page
among the leads moves over once. The bot is refused both verbs and both
conversations.

All of it rests on `mission.agents_writable`. Without it (an older Mac) the
Scout Agent stays among the leads and the Delivery Agent keeps the page that
only reads (`DeliveryLeadView`). Pinned by
`ios/BobPhoneTests/StandingAgentTests.swift` and `DeliveryLeadTests.swift`.

## The Comm tab talks to Lead Agents

**The leads' chat** (`CommView.swift`, reached from that lead's own row on
Agents, which opens the chat on its tab; `comm` links and saved places land there, and
the leads keep the screen word `comm`) talks to **Lead
Agents**, the Mac's standing lead agent, which answers and acts
(`docs/context-host.md`). **The phone always draws it as a chat** (5 Dec
2026, `CommChatView.swift`; rules in `CommChat.swift`, byte-equal with the
Mac's, run under `swiftc` by `test_comm_chat.py`): the person on the right,
Lead Agents on the left, tool runs folded into one `⚙ n steps` line, from
the session's **journal** on the one watched conversation, followed about
every second while it is `running` or a send waits (at home
`followConversationOnce`, away `tookPush`) and released off the front. A
**new** answer arrives whole (13 Dec 2026): the finished text fades in over
150 ms (`CommPhoneArrival`, cut under Reduce Motion), selectable from its
first frame, and the newest reply wears a 2 pt cyber-green left edge for 2 s
that then fades (`CommChat.edgeOpacity` / `edged`); history is simply there.
Replies are drawn in **prose** (system sans 15, 4 pt line spacing; code blocks
stay mono). The page is read every second for 30 s after a send or the tab's
focus even when idle. **No welcome flash:** the empty-chat welcome and its
rain draw only once the cursor has caught up with the Mac's last turn (or the
Mac has said why there is none); until then one quiet "loading the
conversation…" row. A question or permission ask gets `AnswerBox`'s
buttons under the turns. The phone **never mounts the emulator on Comm or
takes the terminal watch**.
**Reading (13 Dec 2026, `docs/comm-composer.md`, *Reading and history*):** a
long press on a reply raises Copy / Copy markdown / Share; a code block carries
a 22 pt header with a copy button (44 pt target); a tapped bubble shows its time
for 3 s; day dividers (`CommChat.startsDay`) and earlier messages brought by
**Load more**, which fold away again at the newest (`docs/comm-composer.md`,
*Load more*; the Mac's window and rules, byte-equal). A phone copy is counted
nowhere.
**Holding still (22 Dec 2026):** scrolled up, the message being read stays where
it is on screen (`ChatPlaceKeeper`, the held window, the refresh line in room
of its own above the chat); a permission or the keyboard no longer scrolls, and the button
over the chat says `↓ Newest`, `↓ n new` or `↓ Needs your OK`
(`ChatHoldsStillTests`). On iOS 18 and later the scroll geometry says where the
reader is (`CommChat.bottomStep`); iOS 17 keeps the foot row's signal.
That arrival is only the quick way: once no finger or fling moves the chat,
where it rests decides (`CommChat.restsAtEnd`, `ChatPlaceKeeper.confirmRest`),
so a reader at the end, or whose own last move reached it, has no button and is
taken on to whatever landed in that moment. With a finger down at the very end,
a message landing below, or the oldest row leaving above for it, moves no word.
On iOS 18 and later every row of the drawn window is drawn (`ChatStack`), since
a lazy column guesses the height of unbuilt rows and can leave the chat empty;
iOS 17 keeps the lazy one.
A row is drawn again only when something it shows changed (`ChatRowFacts`),
and the chat's lights rest in another tab, while the app is not active and
under Reduce Motion (`LayerLoop`).

The **message field** is the foot (`MessageField.swift`, 23 Dec 2026; rules in
`MessageFieldRules` and `FieldLines`, Foundation only, run under `swiftc` by
`test_phone_message_field.py`). One row where the words fit beside the plus and
the round button; once they need a second line at that one width they stand over
the whole width with the controls under them. Both shapes are one set of views
(`FieldShape`), so the text view and its caret survive the change. It shows one
line at rest, three with the keyboard down and a draft, eight while typing (four
where eight would leave under five lines of chat); ⤢ or a pull up takes it to
full height, ⤡, a pull down, a page change or the keyboard going brings it
back. The first line shown is whole and the caret's line is inside, except
after a finger's scroll, which rests on the nearest whole line until the next
key or moved caret. It is the
system face at 17 pt with the system's caret and no cyber effects. The count shows once the words need more lines than
are shown, `n / 2,000` past 80 %.

**A chat keeps room for the keyboard only while its own field is typed in**
(`chatKeyboardRoom`, on `CommView` and `ConversationScreen`), and lets it go
half a second later so the page glides down with the keyboard. Any other
keyboard (an alert's, a sheet's, one iOS forgot to take back) leaves the page
at full height. A page that gains a second typing field adds that field's focus
to the condition, or the keyboard covers it. `phone_chat_room_kept` counts a
page that found the room kept with nobody typing.

The **round button** is Talk when the field is empty and he is ready, Stop while
he works and it is empty, Send once something is in it, and Stop dictating while
a tap's dictation runs. The **plus** holds the phrases (the Chief Agent's six,
"Fix it" filling the field; a lead's `CommRules.menuLines`), Add a photo, Take a
picture, New card and Clear chat…; "/" still lists his phrases. A picture goes
to the Mac as it is picked and wears its own thumbnail; one that did not go says
*Not sent* with Try again.

**Drafts** (`ChatDrafts`, held by `PhoneClient`): words and pictures per page,
written to `chat-drafts.json` with complete file protection and the pairing
digest, read by the first screen that needs them (`openChatDrafts`: a leads'
chat, an agent's sheet or chat, **New terminal**; each exists only once
unlocked), joined to words typed before that, dropped on un-pair
and seven days after the person last changed it (a rewrite never restamps it),
pruned only on a live picture. Sending removes the words and the pictures that
went: a picture still *Not sent* stays, as do words added during the Face ID
sheet. The microphone stops whenever the field leaves the screen, keeping the
words.

**A typed line is queued** (`client.enqueue`, the queued-press rules below),
and the field empties only once it is written down. Each record not yet in the
journal is one bubble (`ChatOutgoing`): *sending…*, *Waits for your Mac*,
*sent*, *Sent, not seen in the chat yet*, or *Not sent* with the reason (a Mac
refusal is never read as landed in the chat, and with no answer only the same
words count), **Edit**
(words and pictures back in the field) and **Try again**. Never "delivered".
A typed message that did not go (refused, read or not, or given up on by the
phone) is never aged out of the ledger (`Receipt.holdsUnsentWords`): its
record is the only copy of the words. One the Mac accepted is not counted.
Its bubble stays with the page, not the session (`ChatPageRules.showsMessage`):
after the Chief Agent restarts it is still in his chat, a closed lead tab's
words are on the main lead's page, and **Try again** sends to the session the
page talks to now, once however often it is pressed (`resendElsewhere`); the
Menu's list of unsent presses does the same for the Chief Agent. Words
from an earlier session that may have landed there (`Receipt.mayHaveArrived`:
any send but a single one the Mac refused) are not drawn where that session's
cached turns hold them, and otherwise read *May have arrived*, never *Not
sent*. The queue list keeps it at any age (`listRows`); the pill
and the note keep their window (`pillRows`).
*Waits for your Mac* means the Mac is not answering (`LinkStanding`), by
either route. Send puts the keyboard away once the press is written down.
A lead's bar is back, the face and name (a button) and **…**: Rename…, then
**End** (the `Arm` slot `missionEnd`) on main or **Close terminal** on another.
Each asks its one question on a sheet (`lookAsk`); only the yes ends or closes.
`mission_open` / `mission_end` ride `post` and are in no `settlingActions` set.

**The field while typing** folds the bar into one strip, 40 pt (`FocusStrip`,
told by `ChatChrome`): face, name, state, how many need the person (the Chief
Agent's chat only), the jump's words while scrolled up, and ⌄ *Close keyboard*.
It is one VoiceOver element with named actions. At full height one line of who
spoke last stands over the field. On the Chief Agent's tab the Queue | Chat
switch stays while typing, below the accessibility text sizes.

**What asks the person stands in the field's place** (`MessageAsk`,
`ChatPageRules.ask`): a permission first, else the open question. One pick-one
question is its own buttons, held five seconds with Undo by `AskPress`, the very
hold the Dashboard and Needs you use (so a hold made on one shows on the others,
and a later answer elsewhere drops it; Face ID at the tap when away, the ask read
again after it, the send synchronous) and **Say something else…**, which brings
the field back.
Several parts or choices are `AnswerBox(part: .sheet)`; a permission is
today's card. An answer the Mac turned down says why under its question
(`AskPress.answerNote`). The draft and pictures stay behind it.

**The conversation** (`CommChatView` with `asksInField`): no ask dock,
permission card or working line of its own (an agent's sheet passes
`showsStep` and keeps the working line), no empty-chat rain, replies at body
size, the person's bubble at most 80 % wide (long press: Copy, *Edit and send
again*, Share), Dark Army's folded lines as centred pills, quiet shapes while
loading and *This chat did not load* with Try again (never for a session that
has written nothing yet: that is the empty chat). A chat with `asksInField`
false keeps its own quiet row and says the same reason with **Try again**, in
place of "Can't reach the Mac". The reason, in order: the Mac's own for this
session, the failed read's (`PhoneClient.conversationMisses`), why the Mac is
out of reach, then "Your Mac has not answered yet." after 20 s
(`CommChatView.failureWords`, all re-worded by `ReadTrouble.plain`). Each press
asks again and restarts that clock; an empty chat also clears what was said,
so it reads as loading. A chat with messages keeps them and says under the last
one "Not up to date." with the reason and **Try again**: at once while the
check-in says the Mac is out of reach (whether or not a chat read has failed),
else after two failed chat reads in a row. That line stays while Try again asks. A 404 drops an older failed
read's words. An unsealed home answer could be anybody's, so its words are
never drawn: the chat says "Your Mac did not answer.". A reader scrolled up is
not moved. While he works a pill over
the field (*Working · 1:12 · 2 helpers*) opens **What he is doing**. A report
card offers **Merge** when it names exactly one card the Mac offers Review &
merge for (held five seconds, under the card screen's own id, so one card is
held once), else **Open card**. An agent's sheet passes `asksInField` true,
so this look applies to it too.

**The jump to the newest** (`ChatJump`, Foundation only, one rule for every
chat): shown whenever the reader is scrolled up, on its own line above the field
at the right, so it covers no word; the *Working* pill shares that line. The
person's own message sent while scrolled up takes the same way, and *Needs your
OK* is not said where the permission stands at the field. A press stops a fling, stands the chat at
most three quarters of a screen above the end at once, and glides there in
0.25 s, reading the end again on every frame; a finger ends it; with Reduce
Motion the end is there on the next frame.

**Lead Agents' terminals are pages** (5 Dec 2026, `MissionPages`): a
paged `TabView` swiped sideways, main first, then each `mission.tabs` entry
in the Mac's order, tagged by **tab id**, never by index. The bar's face and
name open a sheet of every lead, the waiting ones first, with **Open another
lead** (`mission_tab_open`; it may ask Claude or Local when the Mac's
`mission.local_offer` says so, and a local page says LOCAL,
`docs/local-model.md`), and one dot per page under it (none with one page);
VoiceOver reads the name as *Lead Agents terminal #2, 2 of 3* and steps pages
on swipe up or down; press and hold the bar for Rename…. Each page keeps its own unsent words and photos
(`ChatDrafts`): the field stays put under the pager and shows that page's
draft, so nothing typed for one terminal is sent to another, and a photo still
uploading lands on the page it was picked on. A
vanished page falls back to main (`MissionTabRules.selection`); a terminal
opened with + becomes the showing page once the Mac lists it, never before
(`pendingTab`); an ordinary update moves nobody. Only the showing page's
chat is `selected`, takes the watched conversation and writes the follow
flag — a neighbour mounted beside it never switches that follow off
(`CommChatView.setFollow`). Helpers stay on the main page.
`test_phone_mission_pages.py` and `MissionPagesTests.swift` hold the rules.

With no lead open the page says *No lead is open* and offers **Open a lead**,
one press of the same `mission_open`; a refusal is drawn under it rather than
under a second Try again. An extra terminal that ended says so.

**Lead Agents is not fleet work.** Its session lives in Dark Army's
own checkout, so without a rule Agents would list it under that
project. `FleetView.rows(snapshot:)` drops every row `CommRules.isMissionRow`
matches (the `mission` origin stamp, else the snapshot's `mission.session_id`
or `mission.tabs` ids): every Team agent, helpers or not, waiting or not, live
or finished. The Leads group on the Agents tab is their place, and a chosen
project hides it. The Mac's `FleetFold.build` applies the same rule; the Comm
tab still draws each by id. `test_comm_rules.py` runs the rule and pins the
fleet's use of it.

**Open-on-appear, once per visit** (a visit: the tab coming to the front). Where
`mission.available && !mission.alive`, the screen posts `mission_open` once per appearance
(`openedThisVisit`), never on a timer; `starting` while in flight, Send
disabled; a refusal is drawn under that button rather than under a second
Try again. The Mac spawns
nothing while one is alive, so a second visit, a force-quit and a Mac
restart re-attach to the same session; nothing on the phone remembers a
session id, so a `/clear` successor follows. An older Mac draws one
sentence. `CommRules` is byte-pinned to the panel's copy
(`test_comm_rules.py`).

**Lead Agents' helpers are tabs** (`CommHelperTabs`, `subagent_conversation_supported`): each is read-only, its own turns watched as `<session>#<agent>` (`ConversationSubject`); a finished helper keeps an open tab, marked `done`.

**Codes read as names in the phone's chat** (23 Dec 2026). A turn may carry
`names` and a card shape `cards`; both are optional on the wire and in the
phone's kept copy (turns held from before have none and draw as sent). The rule
is `CommChat`'s, shared with the Mac (`docs/comm-composer.md`, *Names instead
of codes*). The names pass both sealed doors: a code already in the text, a
kind, a card id and a name, which is a card's title, a plan's words, a commit's
first line or an agent's tab name; never a path, session id, key or token. A
press on a card's name or button opens the card from the board the phone holds,
else reads it from the Mac (an older finished card); when neither has it the
chat says the card could not be read. Raw, Copy and everything sent use the
words as sent.

## The phone does what the Mac does: six verbs, one marker

On 3 Dec 2026 six verbs the panel already drove joined both phone tuples,
each its own line on `LAN_ACTIONS` and on `REMOTE_ACTIONS`
(`set(REMOTE_ACTIONS) <= set(LAN_ACTIONS)` holds), each drawn **absent, never
inert** against a Mac that does not send `parity_verbs_writable` (a bare bool
on `_pipeline_writable()`; absent decodes false). `ParityVerbs.swift` holds
the pure rules and `ParityVerbsTests.swift` and `test_phone_parity_verbs.py`
pin them.

- **`autopilot_fix`** — **Fix with an agent** in the Trouble section of an
  Autopilot goal's page (`AutopilotGoalView`), drawn only while the list is not
  empty and `parity_verbs_writable`; asked once (`lookAsk`), sent by `post` with the goal's id only, never banked
  and never replayed. The Mac opens a Claude terminal in the goal's project
  and answers `started` or a refusal in words, drawn verbatim. Counted as
  `phone_action_sent`.
- **`spawn_terminal`** — **New terminal…** in Agents' Filter menu opens a
  half sheet (`NewTerminalSheet`): an assistant (the Mac's `board.tools`, as
  the panel offers them), a project (the shared choice is the default), the
  local model where the Mac offers one and a first message if you like.
  Offered only where the launcher switch is on, enrolment is stated and a
  folder and a tool exist (`PhoneAdhocTerminal.shouldOffer`). **Start** asks
  Face ID when away, then holds five seconds with Undo (`LookPresses`, id
  `terminal:new`); closing the sheet or changing any choice drops it. A swipe
does not close it while it works or holds typed words (**Close** does), and the
first message is a saved draft until it is typed on the Mac: a sheet that ended
sooner shows it again and says it may not have been typed. The
  write is then queued once (`enqueueHeld`), never replayed after a lost
  reply (`ReceiptLedger.neverReplayed`), and the sheet says the queue's word
  until the Mac answers. A refusal is the Mac's words and a lost reply claims
  nothing (`PhoneAdhocTerminal.halt`). Once started, the phone looks for the
  one new row that appeared after the press left, types the first message
  into it and opens it. The paired bot is refused it by identity.
  The daemon's `open_adhoc_terminal` is the only guard
  and its refusals are drawn verbatim; the terminal handle never crosses the
  door (the reply's detail is the word `started`). On success the phone asks
  for the new agent a few times, matching only an agent absent from every
  bucket before the press, in that project and started since the press, types
  the first prompt through `terminal_input` and opens that agent's terminal. A
  prompt it could not type is said so in words, with the Mac's refusal.
- **`board_accept_outcome` / `board_request_revision`** — **Accept outcome**
  and **Ask for revision** under the card screen's outcome block, with one note
  (the evidence, or the reason), the outcome revision the screen drew echoed
  as `expected_outcome_revision` and a fresh `request_key` per press. Each is
  armed then confirmed in its own slot; a changed note or verb gets a new
  `request_key`. The paired bot is refused both by identity. `board_review`
  ("I have read this close") still accepts nothing.
- **`wrap_up`** — **Wrap up** beside Close terminal on the agent screen and
  on a row's swipe, long-press and More, where the row says `can_close`. It
  is `close_terminal` with `by_person`: the daemon's close finishes the
  session's card as the panel's does, refuses a running session at the press
  and never types `/clear`. Armed then confirmed (`Arm.Slot.wrapUp`), in
  `settlingActions` and judged by the row leaving.
- **`board_reorder`** — **Move up** / **Move down** among the opened card
  line's verbs (`PhoneCardReorder`): a card trades places with a neighbour of
  the same priority, because the store orders by priority first. Sent by
  `post`, unarmed: a move is undone by the other button, and a banked move
  replayed later would land against an order that has changed.
- **`mission_tab_rename`** — long-press the terminal's name in the Comm tab's header:
  **Rename…** (an alert with a field, at most 24 characters, the Mac cleans
  and caps again) and **Reset name**. A label, unarmed, by `post`.

**The two one-press exceptions.** Every other acting verb here is armed then
confirmed. **Move up / Move down** and **Rename… / Reset name** are one press,
by decision: each is reversible by the opposite press, destroys nothing and
starts nothing.

**The card screen fills its column's verb.** `CardActionWeight` is copied
byte-for-byte into `ios/BobPhone/CardActionWeight.swift` and pinned equal to
the panel's by `test_phone_parity_verbs.py`; the bar asks
`CardActionWeight.isPrimary` before it draws a verb as the one filled button,
so a verb that is not the column's is drawn plain. While the Mac says a card
is being worked on (`being_worked`, `docs/panel-window-contract.md`) In
progress names no Done: **Mark as done** is offered on an ended run, or once
the field is `false` (the terminal may still be open). On a live link it
closes a terminal; a session still at work makes it ask first. A Mac too old
to send the field changes nothing. By hand, Done stays in the menu. A swipe
never offers it.

**Comm keeps history.** The Comm tab's chat is the conversation the Mac
already serves (the `conversation` read), oldest first with the newest at
the bottom; nothing new is exposed by the daemon (*The Comm tab talks to
Lead Agents*, above).

**Live when away.** The relay carries sealed request and answer pairs and
iOS suspends background sockets, so a held-open terminal stream cannot ride
it without a new relay frame kind and a held-open sealed route; the away door
stays poll-fed. While a terminal is on screen the phone instead asks the
same sealed `terminal` read on its own loop every 4 s
(`PhoneLiveRefresh.awayTerminalSeconds`, `restartTerminalFollow`), one hop
per ask with a single ask in flight, only while the pane listens, the phone is
away and the app is in front. History, Plans and Scouting re-read
every 30 s while showing and the app is active (`rereadWhileShowing`); a
hidden screen never polls.

The Mac composes a Bearings digest (`docs/context-host.md`) the phone
may read as sealed `bearings` (`bearings_supported`); **no screen draws
it yet**.

## The phone keeps the last picture, and prepares a card by itself

**The phone keeps the last picture it saw.** `HeldPictureStore`
(`ios/BobPhone/HeldPicture.swift`) holds the bytes of the last full `state`
answer under `Application Support/held-picture.json` — `CardCacheStore`'s
discipline: `[.atomic, .completeFileProtection]`, the encode and the write
off the main actor, loaded once behind the Face ID gate, stamped with the
pairing and dropped by `adopt` on a pairing swap or `forget` on an un-pair.
`applyState` remembers on its applied branch, foreground only, floored at
`minWriteInterval` (15 s) and skipped on an unchanged digest.
A delta answer (`sections_unchanged` non-empty) is never remembered — the
held picture is always a whole answer, at most `fullStateFloor` +
`minWriteInterval` behind the screen.
`restoreHeldPicture` is the **second and last** site that assigns
`snapshot` (`snapshot = held`, `test_phone_unchanged_state.py`): on a launch
that has decoded nothing it hands the bytes to the same `Snapshot` decoder
and sets `pictureAsOf` — and nothing else. No `status`, no `lastHeard`, no
`heldStateDigest` (the first poll asks for the whole picture), no `onLive`,
no receipts, no widget: a held picture is not evidence. The tab roots draw
`HeldPictureBanner` — `// as of 5m ago · the Mac is out of reach` on
`FleetAge`'s clock — whenever the Mac is not answering and something has
been decoded.
Pinned by `test_phone_held_picture.py` and `HeldPictureTests.swift`.
**And never goes back to an older one** (22 Dec 2026, `PictureOrder.swift`).
Pictures overtake each other (a push passes a check-in still being read), so
`applyState` compares the Mac's `generated_at`, the short `unchanged` answer's
included, with the newest it applied. An older push is late. An older check-in
is late only if something newer landed after it was asked for (`asked:`, which
both check-in legs capture beside `quotedBoard`); if nothing did, the Mac's
clock stepped back and the picture is current. A late picture applies nothing
and keeps every digest, `heldWire` and the resync floor. No time (an older
Mac), another pairing or an equal time is never late. The held time is kept
over `stop()` and `start()` and cleared with the pairing. Pinned by
`test_phone_picture_order.py` and `PictureOrderTests.swift`.
A board that came as a per-card delta (`docs/transport-contract.md`, *The
board rides as a per-card delta*) is merged by `BoardCardDelta.merge`
against `heldWire.board.cards` before `heldWire = decoded` and `snapshot`,
so the screen never holds a partial board; an id the wire copy lacks takes
the mismatch rule, as does a delta answering a board digest other than the
held one (a socket push landed mid-flight; `quotedBoard`). It is not a whole picture: it neither resets
`fullStateFloor` nor reaches `HeldPictureStore`. `BoardCardDelta` is
byte-pinned with the panel (`test_board_card_delta.py`).

**And opens a buzz from it.** A tapped notification is resolved **held
first**: `NotificationDestinationView` is a thin view over
`NotificationDestinationModel` (`NotificationDestinationModel.swift`), whose
synchronous `open()` runs before anything is asked of the Mac — it reads the
buzz's entry out of the notification log by receipt and hands it with
`client.snapshot` (live or restored) to `HeldDestination.resolve(entry:
snapshot:)` (`HeldDestination.swift`), a pure Foundation-only rule: the
card when `cardId` is in `snapshot.board.cards`, else the agent with its
category through `PhoneInbox.uniqueAgent`, else `.words(entry)`; nil with no
entry at all. The held view is drawn under `HeldPictureBanner` — the amber
`// as of … ago` line on `pictureAsOf` (the entry's own `seenAt` where no
picture was ever decoded), its tail `checking with the Mac` while a resolve
is in flight — as the same `PhoneCardDetailView` or `AgentDetailView` the
live page draws, or `HeldNotificationWords` (title, second line, when it
arrived, the kind only where a page once said it; every line wraps). The old
"Offline. This notification will open after Dark Army reconnects." sentence
is drawn **only** when there is no held view. Then `resolve()` — today's
live path verbatim over injected closures: one `refreshNow`, the receipt
page only when `status == .live`, else `offline` — runs as before and keeps
re-running on every changed `generatedAt` and on `status` turning `.live`
while no page has landed, so the live page replaces the held view the moment
the Mac answers, without another tap. **The held view yields to any page,
available or not**: it is drawn only while `page == nil`, so a page the Mac
answered with but marked unavailable (expired, an older Mac, no history)
falls through to its reason — the Mac has spoken, and a held view under
"out of reach" would contradict it. A `resolve()` that ended `offline`
draws Retry under the held view (dim while a resolve is in flight), so a
live Mac that answered nothing this once leaves something to press. **A
held view is never mistaken for a live one**: it consumes no receipt
(`router.consume` and `rememberNotification` stay on the live page's branch;
the swipe stays refused while `page == nil`, Close still consumes), assigns
no `snapshot` (the two permitted sites stay two), quotes no digest, sets no
`status`, `lastHeard` or `onLive`, and posts nothing of its own — every
control on those screens still goes through the queue, the person's press.
`HeldDestinationTests.testATappedReceiptComposesFromTheHeldPictureWithoutAFetch`
is the success criterion in code: `open()` composes the card with the
injected refresh and fetch counters at zero and under two seconds, and
`resolve()` against a not-live stub refreshes once and fetches never.
Pinned by `test_push_subject.py`, `test_phone_sheets.py` and
`HeldDestinationTests.swift`.

**And the phone keeps a log of the buzzes it saw.** `NotificationLogStore`
(`NotificationLog.swift`) holds `NotificationLogEntry` rows — `receiptId`
(`""` for a buzz from a Mac older than receipts; the `id` is then a UUID
minted at bank time, so two such buzzes never merge), `title`, `subtitle`,
`sessionId`, `cardId`, `kind`, `seenAt` (`UNNotification.date`), `tapped` —
under `Application Support/notification-log.json` with `HeldPictureStore`'s
discipline: `[.atomic]` then `.protectionKey: .complete` inside
`Task.detached(priority: .utility)`, writes chained in order, `load()` once
behind the Face ID gate, stamped with the pairing token and dropped by
`adopt` on a pairing swap or `forget` on an un-pair (`forgetPairing` now
drops four stores). `NotificationLogEntry.from` reads exactly the two lines
and the three ids (`receipt_id`, `session_id`, `card_id`) off the
notification and nothing else — no `act`, no `request_id`, no body — and
**never a kind**: the payload carries no kind key (`push.js` turns it into a
sound), so `kind` is `""` until `PhoneClient.fetchCatchUpPage` lands a 200
page for a `receipt_id=` query and `enrich(receiptId:page:)` fills `kind`
and `title` from its first `DecisionItem` where the entry's field is empty
— and `sessionId` / `cardId` only from a page of exactly one item: a
collapsed "N agents need you" receipt spans N decisions and binds no
subject, or the held open would aim at the first agent's card. The file is
decoded tolerantly (`init(from:)` over `KeyedDecodingContainer.value`,
`CachedCard`'s rule; `id` falls back to the receipt, then a fresh UUID), so
a record missing a key never blanks the log. **Four sources**, all through `PushRegistrar.bank`
into a memory-only `banked` list (the delegate and the tray reads run before
the gate, and the log is a protected file read only behind it): the tapped
buzz (`didReceive`, `tapped: true`, banked before the route is taken), the
ones waiting in the tray when the app opens (`clearBadge` reads
`deliveredNotifications()` **before** it clears), the ones the Mac's quiet
word clears (`clearDeliveredIfQuiet`, the same read-then-remove) and the
ones that arrive while the app is open (`willPresent`, which shows none
of the Mac's while Dark Army is on screen).
The unlock block drains it — `client.absorbBankedNotifications(token:)`
after `PhoneRouter.pair(token:)` and after `notificationLog.load()`, with
the Keychain record's token (a cold launch has not set `client.record` yet)
— and `absorb` merges by receipt (the earliest `seenAt`, `tapped` ORed, the
first non-empty field kept), prunes past `maxAge` (30 days) and `maxEntries`
(200), stamps the token and writes; an empty token keeps nothing. A bank
made while the gate is already open — a buzz that arrived on screen, one
the Mac's quiet word cleared — drains at once through
`absorbBankedNotificationsIfOpen`, refused until `start(record:)` has run
(the unlock block's `.restart` arm or the pairing `onChange` — both behind
the gate) and `notificationLog.loaded` is set (only the unlock block does),
so the file is still never written before the process's first unlock and
never over the entries it already holds (after a re-lock inside `BackgroundGrace`
the session survives and a bank does write, the footing
`heldPicture.remember` already has). `load()` reads the file **once per
process** (`guard !loaded`): the gate re-runs at every unlock while writes
are chained detached tasks, and a re-read with one pending would take the
older file and lose the entries just drained from the bank; after
`forget()` / `adopt` the file is gone, not replaced, and no other process
writes it. A kill between the tray read and the unlock loses
what was banked, never the receipt, which the router keeps on disk —
stated, not fixed: writing before the gate would put the person's
notification titles on disk outside the discipline every other phone store
keeps. An un-pair drops the banked list with the log
(`PushRegistrar.forgetBanked()` beside `notificationLog.forget()`): left
there, the next unlock would file the old Mac's buzzes under the new
pairing's token — and the unlock gate's `else` (no Keychain record after
`pairing.load()`) drops it again, because `bank` keeps accepting while the
phone is unpaired (an old Mac pushes until its own un-pair; the proven-goodbye
path unregisters nothing) and a guard inside `bank` would lose the cold launch's
tray, whose read runs before `pairing.load()`. A pairing becoming current
drops it a third time: `start(record:)` calls `PushRegistrar.forgetBanked()`
when the token differs from `client.record`'s (compared before `stop()`
nils it), because between an un-pair and the next scan no gate re-runs,
the foreground drain refuses and `bank` keeps accepting, so the pairing
`onChange`'s `start` and the first drain under the new record would file
the old Mac's entries under the new token; the cold launch and the gate's
`.restart` lose nothing because the unlock block drains before it calls
`start`, and a same-token restart keeps the bank. **Catch up reads it when the Mac is out of reach**: with
`offline || client.status != .live`, a *Notifications this phone saw*
group under `HeldPictureBanner` (its tail the fleet's rule: `checking
with the Mac` until `status == .unreachable`) lists
`notificationLog.entries` newest first (title, second line, `FleetAge` age,
one `spoken` sentence), each row a `DecryptButton` that resolves through
`HeldDestination.resolve` and opens the held card or agent as its own sheet,
or, for `.words`, unfolds the row in place. The widget and
`BackgroundRefresh` never read the log or the resolver. Pinned by
`test_push_subject.py`, `test_phone_held_picture.py`,
`test_phone_offline_and_receipts.py` and `NotificationLogTests.swift`.

### A new idea, in two taps

The plus opens a sheet (`PhoneTopBar`, large detent, grabber; a sheet already
up is closed first, `PhoneRouter.whenSheetGone`) on one growing box with the
keyboard up. **Save** keeps the whole thought as the instructions, with a
title made on the phone from its first sentence (`IdeaCard`, whose limits and
refusals are the store's). **Plan it** has the assistant write it up; the
written page offers **Plan it now** (five seconds of Undo, `CardPress`; one
held receipt, so it sends with the page gone) and **Save for later**. Project,
assistant, pictures and details are one step away. The pages are
`IdeaPages.swift`, the bar and the one status line `IdeaRules.swift`
(`IdeaBarRule`). **Leaving keeps the draft** (`OutboxStore.closeDraft`): no
question, "Draft kept" with Delete for five seconds, and on Prep the row
*Draft on this phone* (`IdeaDraftRow`) with Finish. A lock keeps the draft
open, so it comes back. A draft behind a held or unsent Plan it now is
dropped only when the Mac has the card (`settleDraft`).

**And PREPARE keeps working with the Mac out of reach**, with the person's
own Anthropic key. `AnthropicKeyStore` (`AnthropicPrepare.swift`) keeps it
in the Keychain — `kSecAttrAccessibleWhenUnlockedThisDeviceOnly`, never
synced — under Settings → Advanced → *Key on this phone* (its ends …1234,
Replace, Remove; the key is never shown back). The composer's
`prepareRouteAvailable` is "the Mac, or this phone": `phoneRoute` is
`offline && AnthropicKeyStore.hasKey`, decided per press from the poll
loop's own verdict. `PhonePreparer.prepare` builds **the Mac's prompt**
(`PreparerBrief.text` / `modeHeadIdea`, byte-pinned to
`card_preparer_brief.BRIEF` and `card_prepare.MODE_HEAD_IDEA`, through
`CardPrepareRules.promptForIdea`), sends one `POST` to
`api.anthropic.com/v1/messages` on `claude-haiku-5-5`, and reads
the answer with **the Mac's readers** — `CardPrepareRules` is a
Foundation-only port of `card_prepare.py`'s parsers and refusals, sliced
and run under `swiftc` against the Python functions by
`test_phone_prepare_parity.py`. The roster is the helpers Dark Army ships
minus the preparer (the Mac's `_roster_verdict` drops an undeclared one at
create, never refuses); the FOLDER menu is the catalogue's roots; photos
refuse the phone route in words. The result is the composer's own
`PhonePrepareResult` with `preparedVia: .phone`, so the apply block is
shared, and the line under the button says which side answered. **The key
leaves the phone to Anthropic and nowhere else**: the URL is a literal that
appears once in `ios/`, the one reader of `AnthropicKeyStore.load()` is the
preparer, the answer comes back as fields and never as a body, and the
parity test greps every transport, store and widget file for the store's
name.

**The new-card form's assistant block also draws each offered assistant's
token usage**, as `ComposerUsageRow`, off `client.usage` through
`ComposerUsageRule` — the same bars the Usage tab already holds. Every
offered assistant shows its seven-day used percentage; Claude also shows
the five-hour window. **One column per assistant, under its own tile**
(the tiles are drawn `fills`, equal widths, so the columns line up) and
each window on its own line — `7d 42%` over `5h 18%` — never one run-on
line. A stale or missing bar is `–`, never a zero. The row is read-only
and starts no poll of its own: it redraws when the existing check-in
assigns `usage`. Pinned by `host/tests/test_phone_composer_usage.py` and
`ComposerUsageRuleTests`.

**The form offers Build / Scout** (`kindControl`, the Mac composer's
chips, on the Details page) only against a Mac whose board says `scout_supported`; an older
Mac drops `kind` on `board_create` and would write a build card, so the
control is absent there rather than present and ignored. `kind` rides the
create, the banked outbox entry and the draft only as `"scout"`; a scout
draft has no plan, so Plan it now and start-when-planned are absent for
it. `test_scout_cards.py` pins the three files.

**A scout's report is its own section** (`CardSections.Section.report`,
`REPORT`, on every scout): "still out" words before the attach, then the
text off the on-open `card` read (`CardFull.report`, `_card_report`,
`_card_plan`'s twin) through `MarkdownText`, or the path and why not.
Above the text, the card's stored `report_verdict` · recommendation word
through `ScoutVerdictLine` (byte-pinned in `ScoutReports.swift`), drawn in
full and absent on an older Mac.
Under a Done scout's report, **Promote** (`PhoneActions.boardPromote`),
one press, unarmed, drawn only where the board says `promote_supported`.

## A glance is not a reconnect

`.inactive` locks the screen (`lock.lock()`) and **leaves the poller
running**; `.background` pauses it (below). The unlock path keeps a
running poller and restarts a stopped one. A Control Centre pull, a banner
or the Face ID sheet before an away write therefore comes back to the
picture it left, not to attempt zero and a fresh check-in. The app-switcher
snapshot still shows the lock screen, which is what the lock was for.
Pinned by `test_phone_glance.py`.

**A lock ends an open search first** (`SearchTeardown.end()`, in the same
turn, before `unlocked = false`; `forget()` does the same before
`pairing.clear()`): removing the app's tree with a search still open in the
tab bar's search field crashes UIKit ("Tried to invalidate an assertion that
is already invalid"). The lock is not delayed, and the unlock comes back to
Search.

**And a brief backgrounding is not a reconnect either** (21 Sep 2026).
`.background` stamps `PhoneClient.departedAt` and flushes both counter
pairs to the Keychain (`suspend()` — nothing is torn down: the loop, the
channels, the record and the held digest stay). While departed the loop
polls nothing (no check-in, no attempt noted), and it stops itself past
`BackgroundGrace.window` (300 s — deliberately below the 15-minute
background-refresh floor, so a `BGAppRefreshTask`'s own client never
shares the `to-phone` mailbox with a stale loop; a pop there is a
removal). The unlock gate decides in one place, `BackgroundGrace.verdict`:
back inside the window with the poller alive, it keeps the poller and asks
for exactly one check-in now (`wake()`, which waits out a check-in the
system cut mid-flight rather than joining it, then polls with
`probeHome: false`); back later, or with nothing running, it starts fresh
as a cold launch does. The gate's `load()` re-publishes a record whose
counters moved (`suspend()` landed them, and `PairingRecord`'s synthesized
`==` sees them), and the pairing-record change handler ignores a
counters-only change while the poller runs
(`BackgroundGrace.keepsPoller` over `PairingRecord.identity` — everything
but the four counters; a changed address, list or key still restarts), so
that publish cannot undo `wake()`. `wake()` waits for the `polling` slot to
clear, not merely for the cut task's value, since the loop's own
continuation clears it after the value's waiters resume. The lock at
`.background`, the widget reload and the refresh booking are unchanged;
`departedAt` is memory only, so a process iOS killed starts fresh. A
check-in that lands while departed (in flight at `.background`, finishing
in the seconds before iOS suspends the process) applies the picture, the
digest, the counters and `lastHeard` but fires **no `onLive`** — both
`applyState` sites are guarded on `departedAt == nil` — so the outbox
drain and the `.sent` receipt replay never ask for Face ID behind the
lock (`LAContext` cannot present from a backgrounded app; a queued press
would close `.stuck` with no prompt shown); they wait for `wake()`'s
check-in, made after the person unlocked. What a return inside the window shows: the
picture you left, the AWAY badge still up (`status` stays `.live`),
until the check-in lands — never the
offline line or a fresh relay round trip. Pinned by
`test_phone_background_grace.py` and `BackgroundGraceTests.swift`.

## The phone comes back where you left it

Every lock tears the hierarchy down, so the app keeps a small note of where
the person was (26 Sep 2026): the tab, the Menu section and the tab the Menu stood on (`menuHost`, `""` in an
older file; while the Menu is in front `tab` is `menu`, so an older build still
restores it), the Settings push (`push: "profile"`),
the sheet trail, what is typed in Magpie's field and not yet sent
(`magpieLink`, a link or a half-typed question; `""` in an older file) and, per rung, the agent page and the text typed into it —
an agent reply, a card's touched editors with the revision they were typed
against (`draftTouched` stops the reseed and `editRevision` is what Save
quotes, so a card changed since is refused with the Mac's copy, never
overwritten; touched text with no revision is not restored, and an editor
reopens only with its own text), its message
box and its *What should change?* box. That box's words also outlive a closed,
backed-out or swapped sheet (memory only, this pairing only). Words typed for
a Reopen are dropped once the card is seen to have left that finished round
(`done_at`), and a box left open over an edit that landed meanwhile closes. The
card's status note is the Mac's words, not the person's, and is
not kept; nor is an open conflict, which the next Save raises again.
`PhonePlaceStore`
(`ios/BobPhone/PhonePlace.swift`, Foundation only) holds it under
`Application Support/place.json`, written `[.atomic, .completeFileProtection]`
by `flushNow()` on the line after `outbox.flushDraftNow()` in both
`.inactive` and `.background`, before `lock.lock()` — `ContentView` hands
the store a `compose` closure reading the live hierarchy — and debounced on
every tab, section, trail or profile change. A crash between those loses
only text typed since the last one. The file carries the SHA-256 hex of the
pairing token, never the token; the unlock gate reads it after
`client.notificationLog.load()` (a protected-read failure retries at the
next unlock, `PhoneRouter.restore`'s rule), `adopt`s the pairing right after
`PhoneRouter.shared.pair(token:)` — another Mac's place is deleted, file and
all — and only then `arm`s it; a pairing made while unlocked is adopted in
the record's change handler, and `forgetPairing()` (the deliberate un-pair
and the Mac's proven goodbye alike) and an unpaired gate delete it. **Applied once per
unlock, after Face ID**: `ContentView`'s one arrival runs `applyPlace()`,
then the draft's tab, then the router's slot. The tab and section land at
once; the trail waits for a picture (`generatedAt != 0`, the held one or the
first live one) — or is dropped, its text kept, the moment the person
moves off the restored tab or section first — and is cut by
`PhonePlaceRules.cut`: from the bottom, an
agent by session over all five buckets, a card by id,
stopping at the first rung the picture no longer lists — a decision, a
changed file, a notification or a Catch up group is never restored, and
nothing is fetched to resolve one. The rungs are rebuilt in one assignment
(`PhoneSheetRouter.restore`), each with its own entry state. **A tap, a
widget link or a banked composer draft wins** (`PhonePlaceRules.wins`): the
place is set aside and only its typed text is kept, memory only, handed to
the next fresh open of that same agent or card (`takeOrphanDraft`, on that agent's remembered page, else the sheet);
a tap arriving after a restore still wins. **The raw terminal comes back
as the page under it**: the cover is a live socket claiming the pty's width and is
never re-attached by an unlock. A fresh open lands on the agent's remembered
page, else the sheet (*One sheet, two buttons*, above); the rung
remembers its own page for Back and for the place, and that wins. Neither
is shared with the Mac's per-session tab memory. Scroll positions are not kept. The
widget and `BackgroundRefresh` never name the store. Pinned by
`test_phone_place.py` and `PhonePlaceTests.swift`.

## Keys typed from away are batched

Away, every terminal send is one relay write against the Mac's key bucket
(`RELAY_MAX_KEY_WRITES_PER_MINUTE`, 10), so `PhoneTerminalHost` holds keys
and sends the batch on a committing key (`AwayKeys.flushesAtOnce`: Enter,
Ctrl-C, Ctrl-D, a lone Escape) or after `AwayKeys.pause` (0.8 s) of quiet,
paced and retried as the pane section above states;
`terminal_input` rides with `refreshAfter: false`, since the 8 s poll brings
the screen back anyway — but **a batch that landed asks for its echo at
once** (`flushAway` → `fetchTerminalBytes()`, a sealed read that spends no
write and checks no lease; 21 Sep 2026): before that the keys were on the
pty from the 200 and the screen learned it only on the next check-in's
terminal leg, which read as a terminal that takes no input. The pane says
so **under** the emulator (`AwayKeys.hint`, in the stack, never a bottom
overlay: with the keyboard up the overlay covered the prompt line) while
nothing else is noted. At home the live stream is untouched.

## Dismiss all, photos away, the lease reminder, the widget's face

**Dismiss all** on Needs you is the Mac's `Inbox.dismissable` rung for
rung (`PhoneInbox.dismissable`: every entry but a permission ask), one
`inbox_ack` per row, behind one 5 s Undo. **A photo picked away stays on the phone** (`local = offline ||
knowsItIsAway`) and a card holding one is banked whatever the route; the
outbox reads `photosNeedHome` as "wait for home", never as a refusal. **The
lease reminder** (`LeaseReminder.swift`) books one local notification
twelve hours before the published `leaseExpiresAt`, re-booked when it
moves and cleared when there is none or on un-pair. **The widget's face
opens its agent**: `FleetSummary.Face` carries `sessionId`, the medium
tile wraps the hero's face in `FleetLinks.agent` (`bobphone://fleet?session=`),
`PhoneRouter.open` holds the id in memory behind the face check and
`applyPendingTab` opens the agent sheet where the fleet lists it. On a cold
start the picture may not list it yet, so the id is kept and tried again at
each picture (`openPendingAgent`) until the Mac has answered after the link,
the person moves on, or a minute has passed.

**Removing the Mac clears the widgets.** `forgetPairing()` ends by deleting the
shared note and the stored last-reload keys and reloading both tiles and the
Needs you control once (from a background run the reload is counted whatever
the ledger holds; a note that cannot be deleted is overwritten empty); with no
note on disk it reloads nothing. No client in the process writes a note for a
dropped pairing again (the tokens are shared), until `start` takes it up.

**The phone switches the bot's access** (26 Sep 2026). Where the Mac
publishes `bot_access` on a devices row (`PhoneDevices.bot`), Settings shows
**Access for a bot** (`BotAccessPage`): for Reading and for Writing, the time
left with its share (`BotAccessRules.timeLeft` / `share`), "On, no end time",
"Ending" (a timer run out by the phone's clock that the Mac still publishes)
or "Off", the five positions (Off / 1 hour / 6 hours / 24 hours / No timer)
seeded and re-seeded from the published mode so a desk change wins, **Restart
the timer** while one runs, and one **Turn off now** for whatever the Mac
publishes as on — by mode alone, never by the phone's clock — writing before
reading. A choice that differs from the published mode posts
`set_bot_access` through `PhoneClient.post` — receipt token, LAN then relay,
Face ID away — judged by `ReceiptEffect.botAccess` against the Mac's
`bot_access`, and **never re-sent**: a record a failed press left `sent` is
dropped by the sweep's `evidenceBeforeSending` before any resend. Sending…
shows while it is out; a refusal is drawn inline under that side in the Mac's
words and the menu goes back to the Mac's current position, a move that never
posts (`botReseeding`, `BotAccessRules.shouldPost`). A side reads off only
once the Mac's grant says so. The key's presence is the version marker: an
older Mac publishes none and the row is absent. The Mac is the authority and
re-checks every request the bot sends (`docs/transport-contract.md`, *The
bot's access is two grants*); `BotAccessTests.swift`.

## Allow, Deny and Acknowledge on the banner

With the desk's per-phone switch on (**Answer from the lock screen**, the
Devices menu → `set_lock_screen_actions`, loopback only), a buzz about one
alert carries an `act` word and identifiers — `permission` with
`request_id` + `session_id`, `acknowledge` with `session_id` — and
`push.js` names the category (`bob.permission` / `bob.acknowledge`) iOS
draws the buttons for. `LockScreenActions` registers three
`.authenticationRequired` actions, so iOS asks for the unlock before the
press runs; the press is **one** write through `PhoneClient
.lockScreenWrite` (a fresh client on the Keychain record, `quietPost`'s
walk — no Face ID sheet, no receipt, no outbox) posting the verbs the app
posts, `permission_verdict` or `dismiss`. The Mac re-checks the pairing,
the lease and the tuple as for any press. A collapsed buzz, a finish, a
machine alert, or a phone whose switch is off carries nothing and the
buttons are not drawn — the push is byte-identical to before. **A fourth
action, Open review** (`bob.review` / `bob.review.open`), rides a picks buzz on
every paired phone, switch or not: it is `.foreground` +
`.authenticationRequired`, writes nothing, and `LockScreenActions.opens`
hands the run id (`run_id`, `idOK`) to `PhoneRouter.openReview`; the body tap
is unchanged. The app's Needs you row offers the same two verbs, with the arm
in place of the unlock. **A question the agent asked rides `act: "question"`**
(category `bob.question`) when its session can take a typed line: **Reply**, a
text field (`UNTextInputNotificationAction`, `.authenticationRequired`), and
Acknowledge. When the agent offered named choices the buzz also carries
`choices` 1..3 (`bob.question.c1`..`c3`) and the banner draws **Option 1..N**
beside the text field, which is then called **Something else…** (**Reply**
where there are no choices). Each press is one `reply` write through `lockScreenWrite`: the
typed text (trimmed, clamped to 2000, empty writes nothing), or `option` +
`choices` + `offer` (the buzz's stamp; a press without it builds no write) —
the number, never the words, and the Option buttons say only "Option N" (the
body is the question). The Mac resolves the number when the press lands
(`BobDaemon.reply_option_text`, in `api_server`'s `reply`) and **fails closed**:
it refuses in words unless `offer` equals the stamp it computes from the
session's current offer and the offer's length equals `choices`, so an old
banner never picks from a newer offer. A banner `reply` carries a one-time
`command_token` (`LockScreenActions.perform`), so a walk that retries another
host or the relay is deduped by the Mac's receipt ledger and typed once; `reply` is on `LAN_ACTIONS` and
`REMOTE_ACTIONS` already and no list widened. A relay that predates the act
is handled on the Mac (`docs/transport-contract.md`). `LockScreenActions
.press` takes the typed text as a parameter. Pinned by
`test_lock_screen_actions.py` and `NotificationRoutingTests`.

**The banner's three lines are iOS's own rendering of the `aps` dict the
mailbox built, and the phone reads none of them.** Top to bottom: who and
what kind ("Vex wants to run a tool", `aps.alert.title`), the card or
session it is working (`work`, the subtitle) and what is needed (`need`,
the body — "Approve running Bash", the question's text or the agent's own
one-line summary, clamped to 120 characters on both ends; absent where there
is nothing to say). `Push.swift` reads only `act`, `session_id`,
`request_id`, `run_id`, `receipt_id` and `destination_version` off `userInfo`; the
words are for the person on the lock screen, and the app fetches the real
content over the sealed channel once it is open. The wire is
`docs/transport-contract.md`, *And one line saying what is needed*.

A tap on a route buzz (`userInfo["route"]`, `scouting` or `worktrees`, the
closed pair in `PushRoute`) goes through `PhoneRouter.open` as
`bobphone://<route>`, behind the same Face ID gate as any deep link.

**A buzz about one agent may wear that agent's portrait.** The notification
service extension (`ios/BobPhoneNotification`) wakes only when the payload
carries `mutable-content`. It reads `userInfo["face"]` and loads one
portrait from the appex's own bundle, from the folder `FaceFile`
(`ios/Shared/FaceFile.swift`) names: `portraits` for the roster, `brand` for
the Lead Agents and the Chief Agent. The app, the widget and the Lock Screen
card read the same rule. When the signed
entitlements include the communication capability it builds an
`INSendMessageIntent` and applies `updating(from:)`, then writes the
original title, subtitle and body back if those three were rewritten, so
the banner does not become a bare slug. TestFlight signs the app and the
appex with the `.communication.entitlements` siblings, and the app declares
`INSendMessageIntent` in `NSUserActivityTypes`, so the portrait takes the
app icon's place (23 Sep 2026); an export the App ID refuses re-signs with
the plain files and ships with a warning. When the call throws — the grant
is not in the signed blob — the same helper attaches the portrait beside
the words and the app icon stays. The sender is keyed on the slug plus a
fingerprint of the portrait's bytes (`NotificationFace.senderIdentifier`),
because iOS keeps the first image it saw for a sender: a recast that kept
a slug must still show the new face. A slug that is not a cast name,
or a missing file, delivers the original content and no portrait. The
helper sees no pairing secret, no App Group and no Keychain, and it does
not donate the intent. While Dark Army is on screen `willPresent` returns
`[]` for every notice but the phone's own "Your answer did not arrive",
which it shows as a banner with a sound (`AnswerNotice.isOurs`). Until the mailbox sends
`mutable-content`, the extension never wakes and the banner is today's icon.

## The phone goes relay-first once it knows it is away

**The phone goes relay-first for writes once it knows it is away** — its
last successful poll travelled by relay (`PhoneClient.knowsItIsAway`,
`via == .relay`, the same field `BrandBar` draws as AWAY, never a second
derivation): `post`, `quietPost` and `prepareCard` run the sealed leg
*before* the home walk, `upload` refuses in `photosNeedHome`'s words at
once, and the away `poll` probes the address on file first for
`AwayRules.awayHomeFirstProbe` (2 s) and asks the relay only on a miss, walking
every address beside it once a minute — which is what turns AWAY off
again by itself, within one poll of coming home rather than after a
whole relay round (8 Dec 2026). **PREPARE's reply can go
missing and is asked for again** (21 Sep 2026): the press carries a
`command_token` of its own (`PhoneClient.prepareMark`, minted for this
verb and never through `receipts.open` — a draft is not a pending press,
and its whole point is the body `post` throws away), so when the relay leg
ends without an answer — the deadline passed, a poll popped the reply, the
phone slept past the mailbox's expiry — `recoverPrepare` sends the same
body up to `prepareReplayAttempts` (4) more times, `prepareReplayGap` (5 s)
apart, each waiting `prepareReplayTimeout` (30 s), and the Mac's receipt
ledger answers with the draft it already wrote. A replay that lands
mid-write waits on the Mac for that same run and is handed its draft
(`docs/transport-contract.md`, *A press carries a one-time mark*). The Mac
answers the single-flight "already writing" refusal, which a **different**
press meets, with a **202** the ledger skips
(`daemon_board.PREPARE_BUSY_DETAIL`, `api_server._prepare`), so asking again
is never frozen into "give it a moment"; every other refusal stays a 409.
Cancellation stops the loop between hops. **The direct walk's
non-primary candidates share one probe length** (`Client.directProbe`,
4s): only the address on file keeps the action's own patience — 135s for
PREPARE, which is load-bearing at home because `timeoutInterval` is an
inactivity timer — and away that patience used to be spent on silent
addresses before the only leg that could answer was tried. A cold
launch goes the way the last poll went too — `seedRouteFromLastPoll()`
sets `via = .relay` from `lastKnownAwayKey` when the record carries a
relay channel, so `pollOnce` takes its own away branch on the first
poll; it never seeds `.lan`.

**The check-in a person waits on is fast either way (25 Sep 2026).**
`start()` and `wake()` set `wakeCheckIn`, spent by the next `pollOnce`:
when the last poll went home and a relay channel exists, that check-in
tries **only the address on file, for `Client.wakeProbe` (1s)**, not the
walk's eight seconds and the other addresses — at home the Mac answers in
milliseconds, away the relay is tried a second later. A quick probe that
missed is not proof of being away (a slow Mac, a radio waking from power
save), so beside the relay question the same check-in walks
every home address at the ordinary probe length, and a 200 sets
`via = .lan` before the AWAY badge settles — on a `wake()` too, which polls
with `probeHome: false`, so the walk is gated on the quick check-in alone.
The socket follows the last route: away last time, `start()`, `wake()` and
`prewarm()` (from `.active`, while Face ID runs) want it at once; home last
time, it comes up only when the quick probe misses, just before the relay
rung. A home opening therefore
opens no relay line and spends none of the Mac's `peer:1` budget (review,
25 Sep 2026). Any home answer — a refusal included, which leaves `via`
unassigned — closes it again; nothing is sent on it before the unlock, and
a failed or cancelled unlock closes it (`abandonPrewarm()`). A `RelayChannel.request` made while the
line is still coming up (`RelaySocket.comingUp`: a connect actually in
flight — the reconnect ladder's sleep holds no task and never counts — or
open for under `peerGrace` 0.4s with no `peer:` word read yet) waits up to
`RelaySocket.readyGrace` (1.5s) for it before choosing socket or mailbox —
the socket answers in tens of milliseconds, the mailbox in seconds. The
Mac's side of the cost: `peer:0` ends its wake arm, so a line opened at
home holds the mailbox for seconds (`docs/transport-contract.md`). Pinned
by `test_phone_wake_fast.py`.

**And while it is away and on screen it holds the socket lane open**
(`ios/BobPhone/RelaySocket.swift`, the away door's fast lane —
`docs/relay-socket-contract.md`).
A record holding the address (`PairingRecord.relayWSURL`, tolerant decode,
from the pair reply or collected at a home check-in, deliberately outside
`identity` so learning it restarts no poller) gets a `RelaySocket` on its
`RelayChannel` from `PhoneClient.start()`, and from `lockScreenWrite` for
the one press it carries — wanted before the write, closed before it
returns, waiting up to `lockScreenLineGrace` (3 s) for the line when the
last poll went away, because the mailbox alone waits out the Mac's idle
pacing (up to `IDLE_GAP_MAX`, 30 s) and the Live Activity's buttons read as
dead; `backgroundRefresh` never opens a line. The socket is **wanted** while
`via == .relay` and the app is on screen, and on every launch, return and
Face ID prompt until a home answer lands: `via`'s `didSet` opens it on
`.relay` and closes it on `.lan`, `suspend()` closes it at `.background`
(iOS suspends background sockets, so the line is never left to die
invisibly), `start()`, `wake()` and `prewarm()` want it, `stop()` closes it. It builds only
`wss://…/ws?ch=<channel>&side=phone` (`RelaySocket.url`; any other scheme
opens nothing), pings every `pingSeconds` (20) and reconnects on a ladder
of 1, 2, 4, 8, 16 then `maxBackoff` 30 s, reset after 30 s stable. The relay's
plaintext `peer:1` / `peer:0` words are read by the socket into
`RelaySocket.peerPresent` (false on open, reset on close; `peerWord` is the
parse) and never handed to `onText`. **The
request rule**: while the socket is open **and the Mac is on the other side
of it** (`isOpen && peerPresent`) every request — the check-in's
`state`, every press — goes down it first (`RelayChannel.sendViaSocket`,
sealed with the same key and the shared `sendCtr`, timed under
`LinkTimingRoute.socket`); a peerless line goes straight to the mailbox
with no ten-second wait, and a closed socket, a departing peer, a failed
send or no answer
within `RelayChannel.socketDeadline` (10 s) falls the **same** request
through to the mailbox `send` with a fresh counter, so nothing new can fail
in a way the mailbox could not already recover from. A check-in on a line
that has said nothing for `lineHedge` (2 s) is asked on the mailbox too and
the first good answer wins.

**Opening away is bounded and says what it is doing** (`AwayRules.swift`,
`MailboxLine.swift`, `LinkWorld.swift`, `NetworkWatch.swift`; pinned by
`AwayOpeningTests.swift`, `MailboxLineTests.swift` and
`test_phone_away_connect.py`). A fresh picture arrives within 5 s with the
live line, 8 s by mailbox with the Mac awake and 35 s with it resting. The
mailbox has one line per mailbox per process: one POST at a time, one reading
GET, replies handed to the question their `re` names, so a slow check-in never
holds a press and a press whose reply is lost is posted once. An abandoned GET
is left to finish. A failed attempt is retried after `retryPause` (2 s) while
the picture is not live, then at the ordinary cadence after `quickRetries`; a
network change (`NWPathMonitor`, settled over `pathSettle`, at most one per
`pathSpacing`) starts again at once, so nothing needs the app restarted. Past
the resting limit the sentence names what failed (no network, the relay, the
pass, or the Mac not answering).
Every frame the line carries is opened by `tookSocketFrame` under the shared
`recvCtr` — a `reply` or `err` routed by `re` to its waiter, a `push` to
`onPush` — and a `push` lands through the one `applyState` site
(`tookPush`: `departedAt == nil` and `knowsItIsAway` only, then `takeUsage`,
`publishWidgetSummary()`, `lastHeard`) with one `LinkTimingSample(route:
"ws", kind: "push")` whose one figure is how old the picture was on arrival
(the frame's `ts`); a socket that has just opened makes one check-in at
once (`socketStateChanged` → `poll(record, probeHome: false)`), which arms
it on the Mac and fetches the picture. The 8 s cadence is untouched
(`noteAttempt` still `8_000_000_000 : 4_000_000_000`) and keeps running as
the fallback probe. LINK TIMING lists the `ws` route between `away` and
`home` (`LinkTimingSummary.lines`), a `push` row drawing `age … on arrival`
instead of the legs; Connection details gains a `socket` row
(`AwayState.socket`, a word — `connecting` / `open` — never an address or
a health record, absent when no line is wanted). Pinned by
`test_phone_remote.py`, `RelaySocketTests.swift` and `LinkTimingTests.swift`.

**The relay asks the phone for a pass, and the phone's pass comes from the Mac** (7 Dec 2026). Both relays turn away a request without `X-Dark-Army-Pass` before they touch storage or a held line (`docs/transport-contract.md`, *The relay asks for a pass before it touches storage*), so the phone holds one per pairing: `PairingRecord.relayPass`, 64 hex, tolerant decode (absent is `""`), never shown. A fresh pair reply carries `relay_pass`; a phone paired before collects it from the next home `state` reply's envelope (`HomeChannel.request` reads `relay_pass` beside `timing` into `Answer.relayPass`, shape-checked, and `PhoneClient.takeRelayPass` puts it on the live `RelayChannel` and its `RelaySocket` and hands it to `onRelayPass` → `PairingStore.persistRelayPass`, `persistCounters`' token guard, never a publish). **`PairingIdentity` deliberately does not include the pass** — a learned pass must not restart the poller (`BackgroundGrace.keepsPoller`) — and `promote` / `learnHosts` carry the Keychain's pass forward so a published copy never winds it back. `RelayPass.swift` (Foundation and CryptoKit only) makes the per-request tag (`RelayPass.header`), byte-equal to the Mac's and both relays' (`RelayPassTests.swift`, `test_relay_pass.py` through `swiftc`). `RelayChannel.send` with no pass returns `Trouble.noPass` and builds no request; the POST and every held GET carry a fresh tag; a 401 or 503 reads its body and ends the poll at once (`Trouble.passRefused`, `clockRefused`, `relayUnconfigured`: a pass refusal does not heal inside a request), the four sentences being "This phone has no relay pass yet — open Dark Army once on home Wi-Fi.", "The relay refused this phone's pass — open Dark Army once on home Wi-Fi to refresh it.", "The relay refused this phone's clock — check Date & Time in Settings." and "The relay has no push password set, so away access is off — see Relay address on your Mac." `RelaySocket` signs each upgrade afresh and stays `.off` without a pass. Connection details draws one row, `relay pass` — `held` or `none yet — collected on home Wi-Fi` (`AwayState.passHeld`, stamped by `PhoneClient` alone; a word, never the pass). An older build's rewrite of the record drops `relayPass`; the next home check-in collects it again.

## An agent whose question is with somebody else

A row carries `with_who` (a Lead's name, or `Chief`) only while it is quiet
(`docs/chief-agent.md`, *A card's question goes to its Lead first*); it sits
under the sleeping bucket, so no list, badge, buzz or Live Activity admits it.
The phone decodes it tolerantly and draws `with` in the STATE column, the name
at the head of the work line and `with <name>` to VoiceOver
(`WithWhoTests.swift`). An older phone draws `slp`.

## A refusal names its kind

**A refusal names its kind.** `refusals.py` (pure, stdlib-only) sorts every
409's words into the closed `refusals.CODES`, each needle pinned to its
constant by `test_refusals.py`; `ApiServer._with_refusal_code` stamps it as
**`refusal_code`** at `_respond` and in `_sealed_run` right after `_lan_run`,
**before** `_receipts.record`, so a replay carries it. Additive: an older Mac
sends none (clients read `other`), an older client ignores it.

## A refused press says what to do next

**A refused press says what to do next.** `RefusalRecovery` (byte-pinned
between the panel's and the phone's `RefusalRecovery.swift` from `enum
RefusalRecovery {` down, `test_refusal_recovery.py`) maps a kind to a move.
`already` **reads as done** (`ReceiptLedger.refuse(…refusal:)` closes it
`.done`, no error tap). `stale` on the guarded Save (`board_update`, the one
verb on `autoRetryVerbs`) **merges once**: when the other change touched
different fields (`CardSaveMerge.resend`), only the person's fields are resent
at the Mac's revision as a **new** press (`phone_save_merged`); a same-field
change shows both versions. `busy`, and `stale` elsewhere, **offer Retry**: an
armed verb re-arms its own confirmation, never a send by itself; an unarmed
one calls `retryReceipt`. Retry is counted (`phone_retry_pressed`).

## A press is queued, not awaited

**Every press from the phone is written down and released, never awaited.** The receipt (`ReceiptLedger`,
`Receipts.swift`) is the queue entry: `PhoneClient.enqueue` writes it down
in `.queued` at the tap and returns at once, so the control is the person's
again the moment the press exists and Approve then Start on one card is two
quick taps. Nothing on the press path holds `writesInFlight`, awaits the
transport or calls `refreshAfterWrite()`; the snapshot the ordinary poll
delivers is what says a press landed (`receipts.settled(against:)`), so
the cadence rule below is untouched. **One sender**, `flushReceipts`,
kicked by a press and by the same `onLive` the outbox sweep rides (the
retry tick for a held-off press, at poll cadence, no new timer), takes
presses in creation order through `ReceiptLedger.nextSendable`: **a scope
is held only while its own earlier press is unresolved** — `.queued`,
`.sending` or `.sent` (`Receipt.unresolved`); a press the Mac `.accepted`
releases it, which is what lets Approve then Start chain before the
approval shows on the board — the scope being the session, else the card,
else the bare verb, resolved once in `PhoneClient.scopeKey` for `post` and
`enqueue` alike, while two subjects' presses may interleave, the mailbox
serialising them anyway. The sender marks a record `.sending`
(counting the attempt) and hands it to `post` under its original token, so
`command_token` is still minted in one place and the Mac's own ledger
dedupes a replay; `post` closes the record exactly as a replay always has,
so a queued press the Mac refuses is `.stuck` carrying the Mac's words. The
same subject, the same verb **and the same payload** while an earlier copy
is unresolved (`.queued`, `.sending`, `.sent`) is refused at once in the
phone's own words (`PhoneClient.queuedTwiceRefusal`, in
`OutboxStore.transportSentences` for `stillSendingRefusal`'s reason) — a
true double-tap carries identical `fields`; a different press on the same
subject and verb (a reply with other words, a verdict on a second prompt,
the tool then the model, Start sooner then Start later, the autostart dial on then off) queues
behind the first, and only the two answer verbs are keyed on `question_id`
alone; a different verb on the same subject queues behind it too. **The app-open unlock is the face (25 Sep 2026):** `LockGate.unlock()` succeeding calls `RemoteAuth.grantForSession()`, so every `RemoteAuth.authorize()` below returns at once until the app locks again (`LockGate.lock()` → `RemoteAuth.reset()`, on every departure) — one Face ID per opening, none per action. An unlock that resolves after a `lock()` (the lock's `epoch` stepped meanwhile) or with the app in the background grants nothing and leaves the app locked. Un-pairing inside an opening resets the grant, so the new pairing's first away write asks once. The Mac's checks are unchanged: device token, away lease and `REMOTE_ACTIONS`, per request. The rest of this paragraph is the fail-closed path for a write made without that unlock. **Face ID is asked once, at the press**, before the record
exists — a declined sheet leaves nothing queued — and remembered on it
(`Receipt.authorised`), which the sender passes to `post(authorised:)` so a
queue draining from away never raises the sheet again; a press queued at
home that falls back to the relay still asks, by design. **The pass covers
that press, for `replayWindow`, and RETRY asks again**: a record the sender
takes with its pass older than the window — held off that long, or read
back after a relaunch — is closed `.stuck` on `faceNeededLine` rather than
sent on a stale check (fails closed; the sender itself never raises the
sheet), and `ReceiptLedger.retry` drops the pass with the token, so a
re-send made from away goes back to the sheet as a first press does — a
pass carried across RETRY would let one Face ID cover a press re-made
hours later. **And RETRY re-stamps `createdAt`** (4 Oct 2026): the sender's
clock stop is one pure rule, `ReceiptLedger.staleStop` — a press nothing can
check (`.none`, or an answer verb held while landing) past `replayWindow`
closes on `tooOldLine`, a stale pass on `faceNeededLine` — and it reads the
record's `createdAt`, which is when its **token** was minted. Left at the
first tap, a RETRY of a STUCK rebuild older than fifteen minutes closed on
`tooOldLine` again without sending, while that sentence told the person to
RETRY. A retried record is its scope's newest, so it goes to the back of the
QUEUE list and behind any newer press on its scope. **Failed only on later
evidence** (22 Dec 2026): an accepted press whose effect is absent past
`effectDeadline` turns `.stuck` only on a picture **asked for after the Mac
accepted it** (`settled(against:askedAt:)`, both times the phone's). A slow
relay's picture from before the acceptance proves nothing, and a push, which
nobody asked for, may confirm a press and never fails one. A queue press
fails on `queueStillListedLine`, every other on `stuckLine`. The note a screen draws
(`queueNote(for:)`) is bounded the
same way: a refusal older than `refusedShown` is not the note, and a
`.stuck` record wearing a `phoneAuthored` sentence never is — the QUEUE
list is where those live with their RETRY — so a Start refused hours ago
cannot re-arm "Start unplanned?" on a card that has a plan by now, and an
answer that stalled is not the box's note for ever. On the agent screen
the session's one note has two readers, split by verb (`QueueNote.isAnswer`):
the answer box takes an answer's or a reply's refusal, the screen every
other verb's, and only the reader that draws it reads it. The pressed control
wears the queue's mark instead of going grey — `QUEUED`, `SENDING…`, `SENT`
(`.accepted` alone draws `SENT`: the Mac said yes, the effect has not shown
yet; a press the Mac never answered draws `NO ANSWER`)
from `PhoneClient.queueMark(for:)`, spoken as the word drawn
(`Receipt.spoken(mark:)`: "Queued", never "Sending" for a control drawn
QUEUED) — and a refusal appears on the row in the Mac's words from
`queueNote(for:)`, the subject's newest refusal **only while it is the
subject's newest receipt in any state**: a fresh press queued behind it, or
a later press the Mac accepted or that landed, supersedes it for good.
Every screen that draws the note reads it **on appearance as well as on
change** (a refusal that lands while the screen is not up never fires
`.onChange`); the card screen arms Start off that note for the plan gate's
two confirmations, once per receipt, in `.onAppear` too. **Drawn is read**:
every screen that draws a queue note calls `readQueueNote(for:)`, which
moves a `.stuck` record wearing the Mac's words to `.refused` — REFUSED on
the QUEUE list for `refusedShown`, then aged and capped like any finished
business, never a row for ever — and **keeps** it, so it stays the
subject's newest receipt and an older refusal on the same subject can never
become the note under a confirmation still armed; a `.stuck` record wearing
a `phoneAuthored` sentence is left alone (nobody refused it; RETRY is what
it offers). **The answer hold rides the receipt**: an answer
is judged by `.questionGone` (`effect(for:)`), so the 200 leaves the
record `.accepted` and the mark `SENT` until the snapshot shows the
question gone, and `ReceiptLedger.duplicate` counts an `.accepted` copy of
those verbs (`heldWhileLanding`) — a second tap is turned away, never a
second keystroke burst. A **reply** on a waiting row is upgraded by
`enqueue` against the snapshot to `.replyHold`, the same evidence with one
difference: it carries the person's words, so it is never dropped unsent as
goal-achieved when the row leaves `waiting` before the sender takes it, and
a row that keeps waiting on the same question (blocked on a permission, a
channel message not yet consumed) closes it `.done` after
`ReceiptLedger.replyHold` (10 s, about the away poll cadence) rather than
`.stuck` at the effect deadline. **The pre-send drop is only for a goal
already reached**: `evidenceBeforeSending` never drops `.cardRevision`,
`.doneScopeChanged` or `.replyHold` (each carries a payload), and the
judge must be one the offering snapshot cannot already satisfy — Approve
carries the digest it asks for (`.planApproved(cardId:digest:)`, landed
when `plan_approved` **equals** it, so a *changed* plan's stale approval
is not "already landed"), and a verb offered on a row already out of the
live buckets — Delete on an abandoned row (`delete_agent` maps to
`.rowGoneAnywhere`), a Hide or Close on a finished one (upgraded by
`enqueue`) — is judged by the row leaving **every** list, not the live
three. The card screen's one-field toggles and Refine are judged by the card too, never `.none`: the assistant by `.cardTool(cardId:tool:)` (the card names the tool asked for), the model by `.cardModel`, the effort by `.cardEffort`, Refine by `.cardRefining` (`refine_state` dispatching or live, a `plan_path` or the card out of Prep — never `ended` or a leftover `refine_session_id`, which read an earlier planner as this press landed and dropped it unsent, 4 Oct 2026). Settling on the 200 alone put the switcher back to the old tile and the button back to "Refine" until the next board frame — from away, a minute — and the press read as "nothing happened"; the pressed control now wears the mark (the assistant caption draws it beside its name) until the frame agrees, and **the tapped value is the one drawn for that whole stretch**: `pendingTool` / `pendingModel` (the `pendingStartWhenPlanned` idiom — view state, set on the tap, cleared when the mark leaves, on a refusal's note, on a refused enqueue and when another card comes behind the view) select the tile the person chose and name the model they picked, while the row dims (`PhoneProviderSwitch` at 0.45 opacity — `.disabled` alone draws a plain tile no differently) and the model menu is held. A dimmed row still on the Mac's old tile read as a tap that missed and was tapped again. `settling`, `settlingAnswers`, `settlingCards` and
`settlingPreferences` are **row-leaving visuals only** (a confirmed Stop or
Delete the Mac accepted; the pressed dial value held until a board reports
it, its backstop counting from the moment the press leaves the queue, and
ended at once with no notice of the phone's own when the Mac refuses the
press — `queueNote` outranks `pipelineNotices`), never a lock on a control.
**A Delete pops its screen when the row or card is gone from the snapshot,
or when the mark leaves with nothing said** — never on the queue's own
`ok`, which means written down: a refusal from the Mac's re-check needs a
screen to land on. The sender walks past a subject whose synchronous press
holds `post`'s lock (`nextSendable(holding:)`) rather than spending an
attempt and a backoff on a transmit that cannot start. **A poll that goes
through ends every `.sent` press's backoff** (`releaseHolds()`, before
`settled(against:)` on both live paths): the hold was written by a
transport failure, the poll proves the transport back, and the next sweep
re-takes the press at poll cadence under the same attempt ceiling — a fresh
`.queued` press behind it on the same scope no longer waits up to
`backoffCap` for trouble that is over. A Face ID sheet
declined on a **queued or replayed** press — one queued at home and
delivered by the relay fallback, or a `.sent` press re-taken outside the
grace — closes it `.stuck` on `ReceiptLedger.faceNeededLine` (a
`phoneAuthored` sentence, drawn STUCK) so it stays a row with RETRY; a
first press that declines leaves nothing, as before. The not-sent
sheet's queue is `ReceiptLedger.queueRows`, **oldest first** so the
order reads, each row led by `Receipt.statusWord` (`QUEUED` / `SENDING…` /
`NO ANSWER` / `LANDING` / `DONE` / `REFUSED` / `STUCK` — a `.stuck` record
wearing one of the phone's own `phoneAuthored` sentences), with RETRY (a
no-op on a `.queued` or `.sending` row: a fresh token mid-transmit would
send the press twice) and DISCARD (off while the row is `.sending`) as
before; a refusal the person read stays listed for `refusedShown` (600 s).
**A stopped press closes by itself** once the board shows what it was for, or
its card is gone from a board that has all arrived
(`ReceiptLedger.stopIsOver`): a refusal in the Mac's words only after those
600 s, and never a press that holds typed words. For a press the Mac never
took the evidence is narrow: a Start closes on a session at work now or a place
in line, not on an ended one, and Review & merge not on a plain review. **A press put in line has
worked**: a queued Start's 409 carries `queued: true` (`board_queue.InLine`)
and closes done, and a place in the merge line (`review_merge_place`) counts
as Review & merge at work; from an older Mac the card's own `queue_state` says it.
**Six presses keep the synchronous `post`**
because the screen reads their reply body: the guarded card Save
(`expected_revision`, whose 409 carries the Mac's copy), card creation
(`OutboxStore`, its own queue), Clear done (count and token off the
reply; every project, or one project through `root` where the Mac publishes
`clear_done_project_writable`) and START PROJECT (`board_start_project`, whose 200 `detail` is the
Mac's report of what started and what was left alone, drawn verbatim)
and START n TOGETHER (`board_start_batch`, whose 200 `detail` is the
Mac's report of what started, what waits and what was skipped; a batch
Start banked and fired later would put work in front of the launcher on
the phone's clock, not the person's)
and Rebuild & restart (`rebuild_app`, which restarts the Mac, so a banked press
fired later would restart it on the phone's clock, and away its reason is
load-bearing);
terminal keystrokes stay on `post` as a stream with their own batching. Pinned by `host/tests/test_phone_action_queue.py` (the four pure
functions under `swiftc`, the wiring by grep) and `OfflineCacheTests.swift`.

## The poll cadence is 4s at home and 8s through the mailbox

**The poll cadence is 4s at home and 8s through the mailbox, and the
screen observes it rather than driving it.** `PhoneClient.noteAttempt()`
is the one site that computes that pause: it returns the `UInt64` the
loop sleeps **and** stamps `link` (`LinkAttempt` — consecutive failures,
the instant the sleep ends, its length in seconds, and the route from the
same `via` read), so the countdown drawn and the sleep taken are the same
number by construction. `ReconnectBar` (`BrandBar.swift`) draws that as
`RECONNECTING… attempt n · retry in Ns · <route>` with one block cell per
real second, in the new look's inks. It holds no `@State`, no clock and no
`via` of its own; the AWAY badge stays the view layer's only `via` read.
`ConnectingView` shows it once `link.failures > 0`, under "Your Mac did not
answer" and the offline sentence — the Mac's or `Trouble`'s own words,
verbatim, never composed there — so a phone that never connects does not
read as frozen. `stop()` resets the note, and
`BackgroundRefresh` — which never enters the loop — gains nothing.
While a check-in runs, `PhoneClient.phase` says which rung it is on
(`PhoneClient.Phase` strings, stamped by `notePhase` alone, cleared
when `poll` ends; `RelayChannel.onSent` marks the moment the mailbox
took the frame); `ConnectingView` and `ReconnectBar` draw it and
compose nothing, and it replaces the countdown only while an attempt
is in flight. Pinned by `host/tests/test_phone_reconnect_display.py`. The one
re-timing is the pause after a failed attempt (`RetryPause`: 2 s while the
picture is not live); a live picture keeps 4 s and 8 s, with **no backoff and
no jitter**.

**A quiet check-in publishes nothing.** Over a whole check-in, not only
`applyState`: the keep branch writes only what moved (`setIfChanged` for
`status`, `lastError`, `via`; `setUsage` for the bars and attribution the
short line carries; Combine publishes equal values too). What changes every
poll by design lives on `LinkClock` (`client.clock`): `lastHeard`,
`pictureAsOf`, the check-in's
`phase` and the widget note's `widgetWriteReport`. `client.lastHeard` etc. are
forwarding reads, and only `LinkBanners`, `ClockReader` (the connecting
view, `ReconnectBar`, Settings' widget rows), `ProfileView`,
`CatchUpView` watch the clock; `LinkBanners` re-evaluates
its stale gate on each tick of it. `noteAttempt()` writes each `link.` field
only on a change and stamps `nextAttemptAt` only while `status != .live` (a
countdown drawn while live must restamp). The Board tab filters once per
redraw: `BoardVisibleCards` partitions the rows at the top of `columnsBody`.
Pinned by `QuietPollTests` (0 client publishes across a whole check-in),
`test_phone_unchanged_state.py`, `test_phone_reconnect_display.py`,
`test_phone_held_picture.py` and `test_phone_board_project_filter.py`.
A chat's turns, bubbles, names and receipts are worked out once per change
(`ChatReading` in `CommChatView.swift`; `ChatHoldsStillTests` counts
`CommChatView.worked`). A Board row never scans the board: its *sooner* slot
comes from `SnapshotIndex` (`BoardStageScreenTests` counts
`Board.neighbourScans`). The card cache publishes nothing
(`QuietPollTests`).
The Dashboard, the Board and a chat only call `show`, so they read the sheet
router as a plain value (`phoneSheets`): a press does not redraw them
(`View.phoneSheets(_:)` sets both ways of reading it).

## The home-screen tile keeps moving with the app closed

**The home-screen tile keeps moving with the app closed, and the widget
still does no network.** The same widget also fills the Lock Screen's
circular slot. `ios/BobPhone/BackgroundRefresh.swift` registers
a `BGAppRefreshTask` (`$(DARK_ARMY_BUNDLE_ID).refresh`, permitted in
`Info.plist` beside `UIBackgroundModes: fetch`) before launch finishes,
books it on every `.background` and again at the top of each run. A run
is a fresh `PhoneClient.backgroundRefresh(record:budget:)` — one bounded
check-in under `budgetSeconds` (24, inside iOS's ~30), cancelled at
expiry, going the way the last poll went (`lastKnownAwayKey`, written
from `via`'s `didSet`): away is relay first then one home probe, home
is two probes then the relay. It wires `onPromote` / counters and
**never `onLive`**, so the outbox — and its Face ID ask — stays shut.

**What a tile says and where it presses.** Every state is said in words, never
a dash or an empty bar (`WidgetWords`), and the widget counts nothing: need
you is `glanceNeedsYou`, working `counts.workingWithHelpers`, the stage counts
`DashboardRules.stages`, "to review" the road's merge pile (`WorkRoad.joined`;
a Mac with no road names that stage "Done"). The small tile is the face and
number, the first agent and its card and a thin limit line. The medium tile
with nobody waiting is "N working", "N in progress · N to review", two agent
rows and the limit; with fewer than two agents, one row or none and four stage
cells. The large tile is up to four agents (one fewer when the first ask's
buttons sit under its row; an asker the list
does not hold gets a row of its own above them), the four stages, the limit and, with fewer than
three agents, up to three "Next up" cards (the review pile, then the queue;
`FleetSummary.nextUp`). The Lock Screen circle is a number and a word, or the
mask and "idle". A nil `chiefWaiting` (an older app, or a Mac with no queue)
draws no line. The presses are `WidgetPress`:

| Surface | Somebody waits | Quiet | Nobody working | Old or not connected |
|---|---|---|---|---|
| small, wide | the named agent, else `needs` | Agents | Board | `needs` |
| circle | `needs` | Agents | Agents | `needs` |
| medium, large | `needs` | Agents | Board | `needs` |
| live card and island | the waiter, else `needs` | Agents | Agents | as fresh |

On the medium and large tiles an agent's row, a stage cell, a "Next up" card
and the limit are links of their own (agent, `board?stage=`, `board?card=`,
`usage`); an old tile draws none of them. The note's `fleet` lists running
agents first and marks no row as waiting while the need-you count is zero.

**The tiles and the Live Activity wear the new look's dark values.** The
widget and its tests compile `ios/Shared/LookColor.swift` and
`PhoneLook.generated.swift`, and `WidgetTheme` maps its roles to `Look`'s dark
side; it is the one place a tile takes colour from. Needs you is the coral
alarm, old numbers say so in amber, red is only a critical usage meter. Fixed
system sizes, nothing under 12pt. The accessory tiles keep the system
background and primary material, because vibrant mode flattens colour.

The Library's Notes (and a project's page) open *What agents should know*
(`KnowledgeView`), a read-only list of one enrolled project's notes, gated on
`knowledgeSupported`; answers wrap, with no `.lineLimit(`. Confirm / Edit /
Mark stale are absent. Pinned by `test_phone_knowledge.py`.

The floor is `BackgroundRefresh.minutes` (15/30/60, Settings → Advanced → Widget),
iOS may stretch it, and the summary carries `dimAfter`
(`max(600, floor + 300)`) so the tile dims to the schedule rather than
at ten; `FleetSummary` decodes it tolerantly. The pairing item moved to
`kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly` — readable with the
screen off — by `SecItemUpdate` in `PairingStore.load()`, never a
delete-and-add. Pinned in `test_phone_background_refresh.py`.

**The tile stays inside WidgetKit's daily reload budget** (21 Sep 2026:
it sat on yesterday's numbers under "1 day" while the app checked in all
day — WidgetKit honours 40–70 reloads a day and *defers* the rest until
the window rolls, and every background run and every departure had been
asking for one unconditionally). The foreground's reloads are exempt and
keep the 60 s / 540 s throttle. A reload with nobody watching — a
`BGAppRefreshTask` run (`backgroundRun`) or a publish or flush after
`.background` (`departedAt != nil`) — is *counted*: it is asked for only
when it would change the tile (`WidgetReloadBudget.worthIt`: the figures
moved since the tile last drew them, or the note the tile holds is past
its own `dimAfter`) and only while the persisted ledger has room
(`WidgetReloadBudget.allows`: three per two hours, 36 a day, stamps in
`UserDefaults` under `stampsKey`). Every reload of any kind records the
note it drew and when (`lastReloadAtKey`, `lastReloadNoteKey`) so a
background run's fresh client reads what the tile holds instead of
reloading blind. The widget's dim entry sits at the note's own
`generatedAt + dimAfter` (never before the next second; a note already
past it draws dim from the first entry), so the departure flush is no
longer what keeps the dim clock honest. Foundation-only, run under
`swiftc` and grep-pinned by `test_phone_widget_reload_budget.py`.

**A state read may carry the usage bars** (21 Sep 2026): the phone sends
`with_usage` on both `state` reads and the Mac folds `_usage_report_for`'s
body in under a sibling `usage` key — on the full picture and the
`unchanged` line alike, after the state digest, so moving bars never change
the digest. `takeUsage(from:)` applies them as the `usage` read does; the
separate leg runs only when nothing rode (an older Mac). **A press closes at
the number the Mac names**: `accept(_:revision:)` lowers a `.cardRevision`
effect to the reply's `revision` when it is below the expected step (a save
with nothing to change), and `refuse` closes `.done` on `inbox_ack.py`'s
two "already gone" sentences (`goalMetRefusals`). **A scout's report is a
document on the card screen**: the on-open `card` read carries `report`
beside `plan` (`_card_report`) and `reportSection` draws it.

## The waiting agent is a Live Activity

**A review run waiting on picks is a subject of its own** (kind `picks`,
the words "pick fixes"): the head of `decisionItems` may be the run's
`r:<run id>` entry (`NeedsYouActivityRule.reviewSubject`, `.reviewPicks`
in `sessionKinds`), ranked after a prompt and a question and ahead of an
agent that merely stopped, the Mac's `live_activity.waiters` run candidate
rule for rule: bound to a live row it wears that agent's nickname, face and
`work`; unbound it says the project with an empty `slug` and `session_id`,
and `runId` alone gives it a face row. `since` is the run's `findings_at`.
The one-entry rule holds both ways — a prompt or question on the bound
session keeps its own entry and the run yields; a plain wait on it is the
run's (`ReviewRules.coveredStates`). Moving on to the buzz that raises it:
`docs/transport-contract.md`, *The buzz says which kind it is*.

**The card's tap** is `widgetURL(FleetLinks.liveCard(...))`: the review link
`bobphone://review?run=<id>` for a `picks` state with a `runId`, the agent link
for any other waiter, else Needs you while somebody waits and the Agents list
when nobody does. The phone has no review screen: `PhoneTab.retired` lands the
review link on Needs you, behind the gate, where the run's entry is listed,
and the banner's **Open review** button does the same.

**The queue's line on the Lock Screen card** (`plans/2026-12-21-lock-screen-question-queue.md`).
The fleet card's summary header row, beside the brand mark, draws one line
from three closed optional fields, `queue_count`, `queue_top_source` and
`queue_top_since` (`ContentState.queueWords`, `QueueLine`): "3 queued · an
agent's question · 14 min" — the number of awake items in `chief_asks_snapshot()`
(clamped to 99; a snoozed item, `snoozed_until > 0`, is left out of the count
and of the top), the asker kind of the **first `blocking`** item in the
daemon's order (`delegate` "an agent's question", `card` "a card's decision",
`chief` "the Chief Agent's question"; a word off `QueueSource.words` draws no
kind) and how long ago it was asked. A queue with no blocking item draws the
count alone; a count of 0 or an unknown one draws nothing. The line is one
`lineLimit(1)` at a lower layout priority than the freshness text, so the card
stays inside the 160pt ceiling. VoiceOver reads "N questions queued" and the
kind. The line is its own link (`FleetLinks.chiefQueueURL`,
`bobphone://chief?pane=queue`): pressing it opens the Chief Agent's tab on
its Queue side (`PhoneRouter.takeQueue`); the
rest of the card still opens the waiting agent. The words of the question, the
asker's name, the options and every id
never ride: the wire is closed (`live_activity.queue_fields` reads `lane`,
`source`, `at` and `snoozed_until` alone). The phone composes the fields for its own start and
update only where the board says `live_activity_queue` (absent means false), from
`mission.chief_asks` by `NeedsYouActivityRule.queueFields`, which restates the
Mac's rule rule for rule, so the two ends agree. `is_up` is unchanged: the
queue alone never keeps the card up. The card's tap is unchanged.

**The one agent at the top of Needs you is a Live Activity** — a card on
the Lock Screen and, on phones that have one, in the Dynamic Island: the
portrait, the nickname and what it wants (`ContentState.askLine`: "wants to
run a command" / "edit a file" / "write a file" / "use the web" / "use a
connected tool" / "use a tool" from a permission card's `tool_class`, the
phone's `NeedsYouAttributes.ToolClass` restating the Mac's name table so a
card the app starts says what the Mac's update will; "wants permission"
with no class, "has a question", "needs you"), a clock counting from when the row went quiet and the card or
session it is working (`ios/BobPhoneWidget/NeedsYouActivityViews.swift`,
one more `ActivityConfiguration` in the widget bundle; `ios/Shared/
NeedsYouActivity.swift` is the `ActivityAttributes` compiled into the app,
the appex and the widget tests). **The subject is the head of
`decisionItems` restricted to session entries of the three kinds the card
can draw a face for** (`NeedsYouActivityRule.subject`) — card entries carry
no face and are skipped — with `slug` from `Cast.character(for:)`, `work`
on the Mac's `_compose_push_work` rule (the bound card's title, else the
name, never `New session`, clamped to 80 — the "unnamed" judgment is the
daemon's, published on the row as `unnamed: true` exactly where the name
is the placeholder and absent otherwise, so the phone reads a flag and
never the string, and an older daemon's row decodes `false`) and `since` = the row's own
`quiet_since` — the daemon's one stamp for the moment the row went quiet,
the number its push carries too, so the two ends agree to the second;
`generatedAt - idleSeconds` stands in against an older Mac (`Agent.
quietSince` decodes 0), and it is the inbox's `since` as well, except on a
permission entry: the list dates that by the ask's own `asked_at`, while the
card keeps the row's moment, the Mac's figure.
`plan(current: subject:)` is the whole decision: nothing → something
starts, changed updates, empty ends, equal (every key but a `since` drift
under 2 s) is no step. **`current` is what is standing, not what was
remembered** — `standing(remembered:activityState:listed:)` reads
ActivityKit's own word first, and an activity ended out from under the
controller (the Mac's `end` landing while the app is alive in the
background, a swipe off the Lock Screen, the eight-hour cap) is nothing
up, so the next agent is a `.start`, never an `.update` of a card nobody
can see; the controller settles this before every plan and on adoption,
and watches `activityStateUpdates` between them. **The two ends rank a tie
the same way**: inside a kind the phone's `PhoneInbox.before` orders by
title (`localizedStandardCompare`), then the target key, never by wait,
and `live_activity.subject` sorts by kind, `title_key` (nickname, else
name, else session id), then `session_id` — so the card the phone starts
for the head of its list is the card the Mac's first update names
(`test_the_ranking_agrees_with_the_phones_kind_order`). **Admission is
the phone's rule on both ends**: `waiting`, an open prompt or a published
notification card (`notifyIds`; the Mac hands the composer
`_notification_snapshot()`'s session ids, never `_active_notifications`'
raw keys, so a card the hysteresis window still withholds admits nothing
on either end) admits a row, a question decides only the
kind, and the one-entry rule holds — a `needs_you` or `manual_check_due`
card bound by `session_id` to a row that merely stopped takes that row's
entry on both ends (`live_activity.carded_sessions`), so neither end
starts a card the other would end
(`test_a_notification_card_admits_a_row_the_phone_lists`,
`test_a_card_bound_to_a_stopped_session_takes_its_entry_the_phones_one_entry_rule`).
A card entry carries no face and is skipped — with one exception: a card
parked on a decision whose `session_id` is a live row (running, waiting or
sleeping) and which holds no prompt or question is itself a subject, kind
`question` ("has a question", no new word on the wire), ranked
`live_activity.SUBJECT_RANK` — prompt, question, a review run's picks,
decision, then an agent that merely stopped — the phone's sorted order
(`NeedsYouActivityRule.decisionSubject`). A decision card with no live
session draws no face; the buzz covers it.
Both ends read the acks: the phone removes acknowledged items, and the Mac
composer hands `_inbox_acks`' rows to `subject` / `fleet_face`
(`live_activity.shown_sessions`' rule), so a dismissed agent loses the face
on a pushed update too. That was a drift until 7 Dec 2026 — a question
acked on a row still in `waiting` kept its face. The buzz gate reads the
same rule (`docs/transport-contract.md`, *A buzz names only what the phone
lists*), so a reminder about a dismissed row is withheld rather than pushed
and swept. **A phone's `dismiss` with a session is an acknowledgement**
(`BobDaemon.acknowledge_session`, on `_lan_run`): the session's live
Needs-you entry is acked as `inbox_ack` would, then any card is dropped —
the Live Activity's, the banner's and the tile's Acknowledge send it, and
`dismiss` alone only dropped a card a question-asking agent does not have.

**The app starts, adopts or ends it; the Mac only updates and ends it.**
`LiveActivityController` (`ios/BobPhone/LiveActivity.swift`, main actor) is
reconciled from `applyState` on every applied foreground snapshot, requests
only while the app is `.active` (`Activity.request` fails in the
background), adopts an existing activity on `.active` rather than minting a
second (`adoptExisting`, which adopts nothing ActivityKit reports ended
or dismissed; extras are ended — **two activities never**), and `endAll`s
on forget, before `stop()` tears the record down. An external end
unregisters the dead token (an empty token, `unregisterIfSent`), which is
what lets the Mac forget the activity and start clean on the next
registration. Each activity's
ActivityKit **update** token rides `PhoneClient.registerActivityToken` —
`registerPush`'s twin, `quietPost`, never a Face ID prompt — under the
sealed verb `register_activity_token`, **only where the Mac states
`live_activity_supported`** on `board`; against an older Mac the card still
starts and ends locally and no token is ever posted. An unchanged token is
not re-sent (`activity.sentToken`); an end posts an empty token. No
push-to-start, no buttons (Allow / Deny / Acknowledge stay on the banner),
no preference: the card follows `phone_push` and `remote_access`, the
buzz's own gates. `stale-date` is `NeedsYouAttributes.staleAfter` (30 min):
a Mac gone quiet dims the card, which draws no clock and says when it was last
heard; iOS ends it at eight hours. With nobody waiting the card says in words
how many agents work ("6 agents were working" once old), who needs you and how
many stand by, and leaves out a count it does not have; the island's compact
pills are the mask with the working count and a check mark, or a clock symbol
once old. The wire is `docs/transport-contract.md`, *The buzz has
a live-card leg*. Pinned by `LiveActivityRuleTests`,
`NeedsYouActivityStateTests`, `test_phone_widget.py` and
`test_live_activity.py`.

**The card is the fleet, and the waiter sits on top.** Its `working` is
working agents and their helpers (`Counts.workingWithHelpers`, the Mac's
`fleet_state`, the menu-bar strip's rule); the card and a widget can differ
until each next updates. The card is up, by sessions and waiters alone, while
`working + attention > 0` (`NeedsYouActivityRule.isUp`, the strip's own
counts, read on the phone as `snapshot.counts` — the home-screen tile's
own numbers, never re-derived) and ends when that sum is 0, so a fleet of
only standing-by agents leaves the Lock Screen clean. The counts, the cost
and the tokens are `fleetState`: `working`, `needsYou` (`glanceNeedsYou`)
and `standingBy` (`counts.idle`), plus `snapshot.fleetFigures` read
verbatim (`costUsd`, `tokensK`, and the last hour's `costUsdHour` /
`tokensKHour` — the Mac composed them in `fleet_figures`,
and the phone sums nothing). The top waiter's face and kind word, the same
`subject`, are drawn above that summary while `sessionId` is non-empty and
are simply absent when it is not. `needsYou` is the one need-you number, so
it may be above 0 with no face (a check by hand has none); a check alone
never puts the card up. The Mac states
`live_activity_fleet` on the board; absent decodes false and `fleetState`
is today's `subject`, so a new phone against an older Mac keeps the
face-only card. The phone posts `shape` 2 with its activity token (the
remembered key is `activity.sentToken.v2`, so an upgrade re-registers
once); an older phone never says, the Mac stores shape 1 and keeps sending
the face-only card, ending it when nobody waits. A mailbox that drops the
five fields decodes them absent, and absent is not zero: a missing count is
said in words ("Working count not known") or left out. The money and token fields are still decoded and are not drawn
on the card.

## Buttons without opening the app: Live Activity, widget, controls

The banner's Allow, Deny and Acknowledge (*Allow, Deny and Acknowledge on
the banner*) are also drawn on three more surfaces, so a person answers
from the Lock Screen without opening Dark Army. Which button a subject
offers is one pure rule, `NeedsYouButtons.offered(kind:sessionId:requestId:)`
(`ios/Shared/WriteIntents.swift`), the Mac's `_compose_push_act` restated:
a `permission` card with its ask's id offers **Allow** and **Deny**
(`permission_verdict`; a permission ask is never acknowledged); a `question`
or `attention` card with a session offers **Acknowledge** (`dismiss`);
a review run, a card with no session, an unknown kind word and a permission
card with no ask id offer nothing.

- **The live card carries the ask's id.** One optional key joins the closed
  set: `request_id`, on a `permission` card whose ask the phone can answer
  (the alert policy's `answerable`), in the relay's id shape, and never the
  ask's words (`live_activity.ACTION_KEYS`, `relay_client.ACTIVITY_ACTION_KEYS`,
  `push.js`, `NeedsYouAttributes.ContentState.requestId`; with `tool_class`
  the card is at most twenty keys — `docs/transport-contract.md`, *A
  permission card says what kind of thing is asked*). A relay deployed before the key builds its state from
  the keys it knows and drops it: the card still updates, and draws no Allow
  or Deny. `live_activity.same` compares it, so a new ask on the same agent
  is a new card. The phone's own card (`NeedsYouActivityRule.subject`) sets it
  from the decision item under `PhoneInboxVerdict.offered`.
- **The row is full width** (UI audit Q3, `NeedsYouButtonRow`): equal
  shares, ≥ 44pt, 12pt apart, Deny leading and Allow (filled) trailing. On
  **the Lock Screen card** a decision is the face at 50pt in a coral ring, the
  name and what it wants, the card title, a coral clock, the queue line and
  the row; the card stays under the 160pt ceiling, dropping the queue line
  first and then the title, and the expanded island is the same card. A stale
  card draws none. VoiceOver finds the words as one element and then **Deny,
  <name> wants …** and **Allow, …** as their own buttons. **The medium tile**
  (`BobFleetTile`) with somebody waiting is the face, "<name> wants to …", how
  long and how many more, the muted "project · card" (from the fleet row,
  never from the ask) and the row. For a waiting agent that is not a
  permission ask the tile's row is a quiet Dismiss beside a filled **Answer**
  (a question) or **Open**, a link to that agent; a question's card on the Lock
  Screen has the same Dismiss and Answer. It draws the same row for `FleetSummary.top` (`Top`: kind, ids, name, slug,
  `tool_class`, composed by `widgetTop()` from the same
  `NeedsYouActivityRule.subject`, decoded tolerantly: an older note has none
  and the tile draws no button); a dimmed tile draws none. The tile's
  reload throttle watches `actionTop`, so a new ask is not held a minute
  behind the counts.
- **Every write is a `LiveActivityIntent`** (`AllowAskIntent`,
  `DenyAskIntent`, `AcknowledgeAgentIntent`), which iOS runs **in the app's
  process**, where the pairing lives: there is no shared Keychain group and
  none is added. Each sets `authenticationPolicy = .requiresAuthentication`,
  so the device unlock replaces the arm / confirm step — the trade the banner
  made — and each makes exactly **one** write through
  `IntentWrite.send` → `LockScreenActions.perform` →
  `PhoneClient.lockScreenWrite`, after the banner's id-shape check. The write is also **fail-closed**: the
  pairing's Keychain item opens after the first unlock even on a locked phone,
  so `IntentWrite.send` sends nothing while
  `UIApplication.isProtectedDataAvailable` is false, and the tile's top item
  is dropped only when the write landed. The card's own `staleDate`
  (`NeedsYouAttributes.staleAfter`, the Mac's `stale-date`) dims it, and the
  row is not drawn on a stale card. The Mac
  re-checks the pairing, the lease and the verb. The widget extension
  compiles the intents but holds only an inert `IntentWrite` stand-in. After
  a press the app drops the tile's top item and reloads the tile.
- **Controls (iOS 18, `@available(iOS 18.0, *)`):** "Needs you" (with the App
  Group note's count when above zero), "New idea" (opens the composer) and
  "Talk to the Chief". All only open
  the app with `OpenURLIntent` (the system opens the URL, so the route holds
  in whichever process runs the control) through the router — `bobphone://needs` and `bobphone://compose`
  (`FleetLinks.needsYouURL`, `newCardURL`; `PhoneRouter.openComposer` brings
  the Board tab forward and its root opens the composer once, behind the
  Face-ID gate). The app reloads the count control with the tile. No
  "pause everything" control: the phone has no such verb in `PhoneActions`.

Pinned by `test_phone_buttons_without_opening.py` (the key at every end,
every write intent demanding the unlock, the openers writing nothing),
`WriteButtonsTests` and `IntentWriteTests`. What no test sees: the system
running an intent from a locked phone, the unlock prompt and the Lock Screen
rendering — checked on a device.

## Talk to the Chief Agent (21 Dec 2026)

Three ways in, one rule. **Hold the round button** in his chat (or the empty,
unfocused field; a press held `ChiefTalkRules.holdSeconds`, 0.35 s, listens
until release; a tap dictates into the field): `TalkPanel` covers the field with
the words as heard, level bars (a still ring under Reduce Motion), *Let go to
send* and *Slide away to cancel*, and a slide away sends nothing and restores
what was there. A refused microphone is said in a card above the field
(`MicNotice`), with **Open Settings** for the permission reason alone; typed
words are never touched. The release runs
`ChiefTalkRules.afterRelease` (`VoiceAskRules.swift`, Foundation only): empty
does nothing; a line while one of his questions is open picks the matching
option of a single pick-one question with `CommChat.spokenPick` (the same
`answer_question` post `AnswerBox` makes) or, matching none, answers it in
the person's own words (`.other`, `AnswerBox.answerInOwnWords`: `other_text`,
no `option_index`); an ask with no pickable options stays in the field with
`keepLine`; otherwise it is sent. A line typed in the composer while one
single pick-one question is open takes the same route
(`CommChat.answersInOwnWords`; the placeholder reads
`CommChat.ownWordsPlaceholder`); photos staged keep the typed route, which the
daemon refuses. The daemon refuses a typed line while a question is open, so
voice never types then (`docs/transport-contract.md`, *An answer may be the
person's own words*). **The control** `ChiefTalkControl`
(iOS 18, Control Center, Lock Screen, Action button) and **the widget**
`ChiefTalkWidget` (`.accessoryCircular`, `.systemSmall`: his face, the
microphone and "N questions wait" or "No questions wait" from the App Group
note's `chiefWaiting`, no line where it is nil;
`.never` entries, no network, reloaded with the fleet tile; past the note's
`generatedAt + dimAfter` the count gives way to "Last heard … ago") open `bobphone://chief?talk=1`
(`FleetLinks.chiefTalkURL`, tagged `control`; the widget's tagged `widget`)
with `OpenURLIntent`: no App Intent of Dark Army's own is added, and a control
cannot record, so the microphone starts in the app. `PhoneRouter.open` stores
the request (`takeTalk()`, consumed once, stale after 20 s) and `CommView(chief:
true)` starts `DictationEngine` on arrival once he is running (over one open
question the field comes back first; over a permission or several questions it
does not listen and the note line says why until that is answered); `CommView` exists
only behind the face check, so a locked phone never starts the microphone. The
next stop runs the same release decision (mode `armed`). Event
`phone_chief_talk_used {entry: chat | control | widget, mode: hold | tap |
armed, outcome: sent | picked | other | kept | empty | refused | cancelled}`. His
chat names him everywhere (header, placeholder, plus, Stop, Send) and draws one header.
Pinned by `test_chief_voice.py`. What no test sees: the microphone, Control
Center and the system opening the app from a control: checked on a device.

**His replies are words only (25 Dec 2026).** Nothing is read aloud on the
phone or the Mac. A saved `voice.speakReplies` is ignored.
`test_no_reading_aloud.py` fails if reading code comes back.

## The Chief Agent tab's question queue (21 Dec 2026)

A question still held with the Chief Agent (`mission.chief_held`, lossy, empty
from an older Mac) is not in this queue: the Queue side shows one quiet
line under its sections, and his chat shows the same line above the message
field while one waits, which opens the Queue side. No count, badge or label moves.
**Show it to me now** is `chief_queue_snooze` with `choice: wake`.

The Chief Agent tab has two sides under his name, and a **Queue | Chat**
switch (`LookSegments`) over them, on the lead tab of no other page. It opens
on Chat, keeps the side left while another tab shows, and starts on Chat again
after a lock or a fresh start. The words and counts are `ChiefPaneRules`
(Foundation only, one table: `test_phone_message_field.py`, case `label`):
*Queue · 3*, *Queue · 0*, *Queue · 2 · 1 snoozed*, and *Queue* alone before the
first picture; the awake number is coral only while it waits and its side is
not the chosen one. It stands at zero, all snoozed, with a silent Mac, while he
is off and in a helper's pane; it goes only at full height and with the message
field's caret at the accessibility text sizes (`ChatPageRules.showsSwitch`).

**Switching loses nothing**: the chat stays mounted and hidden under the queue
(no polling, no touches, nothing for VoiceOver), so its place, the half-written
message and his open ask are there on return, and the queue's picks, typed
words and pending presses live on `ChiefQueueDesk`, owned by the tab. Going to
Queue drops the field's caret and stops dictation. While he himself asks a
question or a permission, the Queue side says so in one line under the switch
that opens Chat (`ChatPageRules.hisLine`); it is answered in the chat alone.
With no picture yet the empty queue says *Connecting to your Mac*.

While questions wait, the bar's label counts them (*3 need you*; a Mac not
answering still keeps the label first, `PillRule.chief`) and pressing it shows
the Queue side (`ChiefQueueSide`, screen `chief_questions`), as the queue link
does; a talk link shows Chat. The newer of those two links wins. The Queue side
is the person's question
queue (`docs/chief-agent.md`, *The question queue*): `MissionSection.chiefAsks`
(`mission.chief_asks`, lossy decode, `[]` from an older Mac) drawn by
`ChiefQueueView` in the Mac's order, in the same three lanes (BLOCKING, RISKY,
NEXT), with each question's options as buttons (the recommended one first,
filled and marked), **Other…** (one typed line) and, for a group of related
questions, **Answer all with the recommended choice**.
Every answer and answer-all is **held five seconds with Undo** (`LookPresses`,
ids `queue:answer:<id>` and `queue:group:<key>`; a second answer sends the
first; Face ID at the tap when away) and then written down synchronously
(`enqueueHeld`); a chat card and this page cannot both answer one question
(`ChiefQueueSend.inPlay(id:)`), and while a group's *Answer all* is held its
questions' options wait for its Undo. *Answer all* stands above its group.
A last row, *N other things need you*, opens Needs you.
**One question never holds another** (22 Dec 2026): every answer, snooze,
bring back and answer-all is **queued, not awaited** (`client.enqueue`, *A
press is queued, not awaited*), at home and away. A question is its own scope
(`ReceiptLedger.queueScope`, `queue:<id>`; a group `queue-group:<key>`), which
`scopeKey` gives the two queue verbs and a Chat question card passes too.
Each card reads its own state off the records (`ChiefQueueSend`): while its
press is in play only its options, Other, Send and Snooze are dimmed, the
pressed pick stays marked and one line says the ledger's word; a refused or
stuck one is live again with the reason under it (the phone's own sentences
too) and the pick and typed words read back from the record. Answer all is
disabled while any member is in play, and its members while it is. A second,
different answer to one question is a duplicate, `.accepted` included. The
effect (`.queueItem`) is judged against `mission.chief_asks`: answered when
the item is gone, snoozed when gone or put off, awake when gone or back, a
group when no member is listed; a picture without the mission section proves
nothing. A queue press is never dropped unsent on that evidence. A group is
sent only on a picture read at that moment and only if its bulk questions are
all ones it named at the tap (the wire carries the group alone; a question
joining while the request is in flight is not covered). A group the Mac
answered in part closes failed with the Mac's reason, on the questions still
listed. A Chat card's press is refused while an answer to that question is in
play, and it draws its options dimmed with the record's word and no refusal
(`ChiefQueueSend`, the queue's own reading). Both verbs stop at `replayWindow`
on `tooOldLine`; a new press on a question removes its failed record, so RETRY
cannot send the old pick.
**An answered question stays answered** (22 Dec 2026). The accepted press reads
"sent — waiting for the Mac to confirm". A queue press refused as "no longer
waiting" (`queueGoneRefusals`) is what a resend meets when the first reply was
lost, so it becomes `.accepted`, not a failure: the next picture without the
item closes it, and one asked for afterwards that still lists it frees it after
`effectDeadline`. The picture that closed an answer is remembered on the record
(`Receipt.landedStamp`, the Mac's time; absent reads 0, no hold), and an older
picture that lists the item reads "answered" with no buttons. A newer picture
that lists it is the Mac asking again, and it is live. A snooze never holds,
RETRY clears the stamp, and a Mac clock that steps back while the app is
running clears every stamp (the held time is memory-only, so a step taken
while it is closed clears none). The Chat card prints what its own press
answered only while the question is listed and its record is neither in play
nor done (`ChiefQueueSend.showsHeldRefusal`), and a ticked card whose record
fails while the question is still listed offers its options again, with the
reason. "Nothing in that group can be
answered together" reads as accepted only on a resend; on a first send nothing
went out, so it fails at once. Dismiss stays on the Mac.
Since 21 Dec 2026 a Blocking or Risky item has a **Snooze** menu made from the
daemon's choices (`MissionSection.chiefQueueSnoozeChoices`, `[]` from an older
Mac hides it); a snoozed item moves to a last **SNOOZED** group with "back at
HH:mm" and **Bring back now**, still answerable, and the tab's label and
the Lock Screen's first Blocking item count the awake items
only (`ChiefQueuePane.countWords(awake:snoozed:)`: "2 queued · 1 snoozed").
An item with `questions` draws every part with its header, one pick or one
typed line each, and a single **Send answers**, greyed until every part has an
answer (`ChiefQueuePane.canSend`); the press posts `option_N` / `text_N`
fields. An older phone's plain answer to such an item is refused by the Mac in
words. An item also carries `link` and `ready` (`""` from an older Mac): one
button under the question, **Open · host** for an https link (`ChiefLink`,
checked again on the phone, byte-equal to the Mac's) or **Open the card** for a
card on the board, 44 points tall. The Mac's `ChiefQueueRules` and the phone's are tested against the same
table; the daemon owns the choices, return times and order. What no
test sees: the drawing and the round trip on a device.

## Siri asks Dark Army

(17 Dec 2026, `plans/2026-12-17-siri-ask-dark-army.md`.) Two App Shortcuts in
`ios/BobPhone/VoiceIntents.swift` (`DarkArmyShortcuts`, the one
`AppShortcutsProvider`; BobPhone target only, never the widget or the
notification extension), so Siri, the Shortcuts app and the Action button
offer them with no setup. Every phrase carries `\(.applicationName)`.
The decisions are `VoiceAskRules.swift`'s (Foundation only, run under
`swiftc` by `test_phone_voice_ask.py`); the intents only wire them.

- **"What needs me in Dark Army"** (`WhatNeedsMeIntent`, `.alwaysAllowed`):
  answers on a locked phone from `FleetSummary` alone: the count
  (`needsYou`, the strip's number), the working count, the top waiter's name
  and its kind words (`NeedsYouAttributes.ContentState.askLine(kind:toolClass:)`,
  the Lock Screen card's own rule), **never the ask's words**. "2 agents need
  you. Vex wants to run a command." A note older than `freshSeconds` (60 s)
  earns one check-in of `checkInSeconds` (6 s) first; a note still older than
  its own `dimAfter` starts "As of 12 minutes ago, ". No note: "Open Dark
  Army once on this phone first." It makes no write.
- Beside the spoken line it shows a small card (`NeedsSnippet`): up to two
  waiting faces with names from the note, and on iOS 18 **Open Needs you**.
- **"Ask Dark Army"** (`AskMissionControlIntent`, `.requiresAuthentication`):
  Apple's phrases cannot carry free speech, so Siri asks "What should I
  ask?". `VoiceAskTarget.choose` sends it to the Chief where his tab is open
  with a session, else to Lead Agents; that one session is checked, written to
  and read, and the reply names who answered. Nothing closed is opened. The
  answer is Siri's own dictation (not the app's
  on-device mic). `VoiceAskFlow.run` then: the
  `IntentWrite.mayWrite` wall (a locked phone sends nothing), a pairing, a
  non-empty question within `CommRules.maxChars` (refused, never clamped), one
  check-in, and `CommRules.status` / `canAsk` over `snapshot.mission`. **Off,
  ended, older Mac or still starting sends nothing, and `mission_open` is never
  posted: a phone never starts Lead Agents.** Otherwise one
  `terminal_input` text line to the mission session with a fresh
  `command_token`, through `quietPost` (`PhoneClient.voiceAsk`), and no new
  verb, tuple, route or door.
- **The reply** is read on a timer (a background run holds no event stream):
  the sealed `conversation` kind every `readEverySeconds` (1 s) until the last
  agent turn after the person's landed turn (`CommChat.landed`, its clock
  slack) is the newest turn and a later read brought nothing new (a "Let me
  check" before the tool steps is not the answer), or `replyWaitSeconds` (20 s)
  after the write, or `askBudgetSeconds` (25 s) overall. The reply is spoken as
  "Lead Agents says: " and at most three sentences / 300 characters (code
  fences become "There is code in the chat."; the rest is "The rest is in
  the chat."). No reply in time, or a Mac without `conversation_supported`:
  "Sent to Lead Agents. The reply will be in their chat, on the Agents tab." (the Chief:
  "on the Chief tab") Never "sent" before the
  write's own 200. The write is bounded by what the 25 s has left (`quietPost`'s
  optional deadline; every other caller is unchanged); if it ends with no
  answer it may have landed, so the line is "I could not confirm Lead
  Agents got it. Check their chat on the Agents tab." (`unconfirmed`), never "Nothing was sent".
- **Siri hears and speaks it.** The question, and the start of Lead
  Agents' reply as dialog text, pass through Siri and are spoken aloud
  (AirPods, CarPlay). Siri's "Allow when locked" switch is the person's off
  switch for What needs me.
- **Counted** as `phone_voice_asked` (`kind` needs or ask, `outcome` one of
  `phone_analytics.VOICE_OUTCOMES`, `duration_seconds`); the write itself is
  counted at the sealed door by `phone_action_sent` and `comm_message_sent`.

Pinned by `test_phone_voice_ask.py` and `test_phone_buttons_without_opening.py`
(exactly these two App Intents outside `WriteIntents.swift`). Device-only:
Siri's voice path, the unlock prompt, whether Siri waits the full 25 seconds
(else the constants are one line each) and the Shortcuts gallery.

## The phone honours the text size you chose, with no ceiling

**The phone honours the text size you chose, with no ceiling, and every
row speaks as one sentence.** `Theme.mono` is the app's **one font seam**
and the only `.system(size:` in its own views: it scales the point size a
call site asks for through `UIFontMetrics` off the nearest text style, so
every screen tracks the system setting at once. There is **no cap** — no
`maximumPointSize`, and **no view may call the `.dynamicTypeSize(_:)`
modifier**, because clamping a subtree is that ceiling by another name.
Layouts reflow instead: ten files read `@Environment(\.dynamicTypeSize)`
and fork on `isAccessibilitySize` (`Theme`, `LookCards`, `UsageView`,
`BoardQueueGroup`, `CatchUpView`, `BrandBar`, `FleetView`, `BoardView`,
`AgentDetailView`, `PhoneSheetHost`),
an Agents row stacking its face, words and end word.
`AdaptiveStack` is the shared `HStack`-becomes-`VStack`; the threshold is
always **read**, never measured off a `GeometryReader` or `UIScreen`.
VoiceOver side: every icon-only control carries a label or is hidden,
`PhoneQueueGroup`'s one button per line is labelled with its card, an arm-then-confirm button says which step it is on, and
`BoardTile` / `UsageWindowRow`
are each one element with a composed `spoken`, and `LookRow` combines its drawn
words — assembled **only** from
the fields that row already draws, with the Mac's own sentences
(`queue_reason`, `dispatch_error`) verbatim. Decoration is silent: the
pixel faces, the meter and the provider silhouettes are
`.accessibilityHidden(true)`. **Nothing announces itself** —
`UIAccessibility.post` was considered and rejected as noisy. The assistant
switcher (`PhoneProviderSwitch`, on the card screen and in the composer, the
menus it replaced gone) is a contained group named Assistant whose value is
the chosen name or "not chosen" ("Sending" while a pick is on its way); each
tile is a button by name carrying `.isSelected` when chosen, its silhouette
hidden; the rule is `ProviderChoice`, byte-pinned to the panel's by
`host/tests/test_provider_switcher.py`. The whole
contract is `host/tests/test_phone_accessibility.py`.
`ios/BobPhone/Markdown.swift` and `Specialists.swift` are **untouched**:
both are byte-pinned to the panel and every phone call path through them
already routes through `Theme.mono`. `panel/Sources/BobPanel/Theme.swift`
keeps its fixed sizes — the Mac has no Dynamic Type — and
`ios/BobPhoneWidget/` is out of scope of Dynamic Type, drawn at fixed
system sizes with its own `WidgetTheme`. The same widget serves the
home screen and the Lock Screen's circular slot; the Lock Screen half
is drawn in vibrant mode where form carries every distinction, and the
circular view deliberately omits `.privacySensitive()`.

## Your Mac names the Mac's battery

`power_source.py` reads `pmset -g batt` on the snapshot executor, memoised
`POWER_SOURCE_INTERVAL` (60s), and publishes the omittable `power` section:
`available`, `present`, a whole `percent`, `source` (`ac` / `battery`) and
`charge` (`charging`, `discharging`, `charged`, `not_charging`,
`finishing`). **No clock rides it** — the time estimate is dropped, so the
section is news only when the battery moved. `MacPower.line`
(`FleetView.swift`) owns the words — charging, on battery, charged, on
power, on power, not charging, finishing charge — drawn as one label on
`MacNowView`, behind Your Mac's first card; Agents shows none. A desktop (`present` false) or an older Mac draws nothing. The
panel decodes it since 6 Dec 2026 for the dashboard's machine strip.
Pinned by `test_power_source.py` and `test_phone_mac_power.py`.

## Your Mac names the Mac's vitals

`machine_vitals.py` reads CPU and memory (psutil), the GPU's "Device
Utilization %" (`/usr/sbin/ioreg -r -d 1 -c IOAccelerator`, the busiest
accelerator, no root) and one ICMP echo to
`1.1.1.1` (`/sbin/ping`, one second's wait) on the snapshot executor,
memoised `VITALS_INTERVAL` (15s) on both clocks, and publishes the omittable
`vitals` section beside `power`: `available`, `cpu_pct` (rounded to 5),
`gpu_pct` (rounded to 5, `null` where the driver publishes none), `ram_pct` (whole), `ping_ms` (5 ms steps under 100, 10 above) and `online`.
**Quantised and clock-free** so it is news only when a figure moves; the
first CPU reading after start measures nothing and is `null`. The echo is
the only outbound traffic: a few dozen bytes every 15 seconds. `MacVitals.line`
(`FleetView.swift`) owns the phone's words — `mac cpu 35% · gpu 60% · ram
64% · net 15 ms`, or `net offline` — drawn on `MacNowView` with the battery line; an
unmeasured figure is left out, never said as zero, and an older Mac draws
nothing. The Mac panel draws the same section on the dashboard
(`DashboardRules.gauges`, gpu beside cpu) and keeps `gpu_pct` in the hour's
history for its own chart (`HeatHourRules.hour`). Pinned by `test_machine_vitals.py` and
`DashboardRulesTests`.

## Deliberate interactions have finite decrypt decoration

`DecryptMotion` and `DecryptFeedback` play one short public caption, and only
when a screen arrives. OPEN runs on completed visible navigation and on a tab
arrival (1.5s), then the caption goes and the photograph holds still. INPUT on
a button and REFRESH on a pull are gone: an enabled press keeps the native dim
and fires at once, and a pull keeps the system's own spinner. The arrival
caption is drawn only while that play is on. A tab root reserves the strip
above its content, always laid out so nothing jumps when a play starts or
ends; a sheet draws the caption in its header row beside the title, the
header's rule lit while it plays, and reserves nothing extra — its content's
surface publishes itself to the frame's `DecryptCaptionHost` and mounts no
strip. Actions never await decoration. Polling,
reconnects, cache changes, receipts and terminal bytes stay silent. One screen
episode at a time, superseded rather than queued.

The clock uses monotonic time, at most 20 glyph updates per second, at most 24
ASCII glyphs, and stops at its deadline after a 0.2s final-caption hold. Semantic
labels and errors stay intact. The caption is Theme.mono, accessibility-hidden
and cannot intercept hits. Reduce Motion shows the finished caption with no
scramble, then hides it at the deadline. Inactive tabs cannot
claim a surface; completed UIKit appearances distinguish navigation from mounting.
Inactivity, lock, unpair and disappearance cancel decoration without changing
terminal or draft lifetime. Native menus, pickers, camera, biometrics and keyboard
keep platform rendering. Evidence and the remaining physical-device checks are in
`docs/mobile-decrypt-validation.md`.

### Collaboration summary

Saved-card and agent Details embed the same version-1 evidence semantics and
focus rules as the Mac (`Collaboration.swift` is byte-pinned across clients).
Five connections are shown initially, with a local disclosure for the rest.
Parent relationships and observed SendMessage attempts have separate labels;
counts remain session-level, never delivery receipts or card outcome totals.
Live-helper, retained-ended, ambiguous, unresolved and present-without-inbox
states remain distinct. State labels describe the stored picture's observation;
the existing home/away/offline freshness presentation remains authoritative.

Navigation rechecks exact current provider/session and card ID/root, uses the
existing PhoneSheetRouter and preserves its bounded Back trail. Helpers open
their owner. Missing Done cards say unavailable in this view. Unknown schemas
or missing sections show unavailable coverage; malformed rows mark partial
coverage. No map controls post actions, create a new client, or add a timer.
Long addresses are inert text and wrap at accessibility sizes. The synthetic
native screen-check entry points are in `docs/card-crew.md`.

## The usability pass: tap targets, haptics, refresh, row actions, search, type floor

Six comfort rules, pinned by `host/tests/test_phone_usability_pass.py` and
`ios/BobPhoneTests/ListSearchTests.swift` (3 Dec 2026):

- **44pt floor.** Every tappable control declares at least 44pt: the project
  chips and the strip's `+`, the Details/Terminal switch, the stage names,
  the raw terminal's page dots and the search lines. A declared minimum between
  30 and 43pt on a control is a test failure; non-interactive frames are not
  counted.
- **Haptics from the central places** (`Haptics.swift`, never per screen):
  `Arm.arm` is a light tap, `Arm.confirm` returning true a medium one,
  `ReceiptLedger.accept` a success and `ReceiptLedger.refuse` an error (a
  refusal that says the goal is already met gives none), and a **rise** in the
  Needs you count on a live foreground poll a warning (`NeedsYouHaptic`) — the
  first live reading is a baseline and taps nothing, a poll tick taps nothing.
  The Board's one `.sensoryFeedback(.selection, …)` stays its only SwiftUI one.
  `Haptics` is a no-op where UIKit is absent, because the host suite compiles
  `Arm.swift` and `Receipts.swift` alone with `swiftc`.
- **Pull to refresh and RETRY.** Comm, Agents, Catch up,
  Checks, Plans, Scout reports, Knowledge, Rebuild, Flags, the card screen, both
  agent pages and the project screen pull. A screen whose content is the poll's
  state asks the client to poll now; the Library and Ideas to borrow re-ask
  their read; the project screen reloads the poll *and* its own reads; the card
  screen also re-reads the full card without overwriting a started draft. The
  failure sentence of Checks carries a **RETRY** (`RetryButton`), 44pt, and a
  `FetchedPage` failure **Try again**; each asks the same read again and is not
  an acting verb, so it does not arm.
- **Row actions without opening the row**, and one search: *Agents, the
  waiting one first* (below) owns the Agents row's swipe and menu; Needs you
  entries long-press to their own verbs. The verbs are
  `InboxAgentVerb.offered(for:)`, the same `can_*`-gated set everywhere. Board
  card lines have no context menu: a long hold there is select mode
  (`CardHold.swift`). Agents has no search line of its own: the Search tab
  searches agents.
- **Type floor.** `Theme.mono` and `Theme.prose` take `max(size, 11)` before
  Dynamic Type scales it, so the 10pt captions read at 11; still no ceiling.

## Agents, the waiting one first

The Agents tab (`FleetView.swift`, `PhoneTab.fleet`; views in
`AgentsListViews.swift`, rules in the Foundation-only `AgentsRules.swift`) is
one list in four groups, in this order: **Waiting for you** (longest wait
first, an unknown wait last), **Working** (newest start first), **Resting**
(most recently rested first) and **Leads**. A lead with an ask stands among the
waiting; the Chief Agent is not listed; no session is drawn twice.

A row is a face, a name, one line (the ask, else the last words, else the
card; then helpers and marks) and one end word: how long it has waited, "8 min
left" or how long it has run, **Done** / **Cut off** / **Lost** / **Ended** /
**Stopped unexpectedly**, or a queued press's mark. No state codes, no context
figure and no column header. A press opens the agent's sheet; a lead's row
pushes the leads' chat on its tab.

**Filter** (beside the headline) holds *All projects*, each project, **Only
with a terminal**, **New terminal…** and **Catch up**. While a filter is on, a
line names it, the project's name opens its page, its branch stands under it,
**Clear** lifts it, and a count says how many wait outside it.

**One menu and one swipe** (`AgentRowActions`, `ListTools.swift`): the swipe is
Close (else Dismiss) and More; holding the row offers Chat, Open its card, Show
the terminal and the verbs in `menuOrder`. **A press is never thrown away**
(`AgentPresses.swift`): Hide, Low priority and Dismiss are held behind Undo at
the foot and re-checked against the agent when they lapse; a verb that cannot
be taken back asks once first (`lookAsk`), then asks for Face ID where away. A
refusal stands on that agent's row in the Mac's words, with no age, until it is
tapped away, that verb is pressed again, or a later press of it from any
screen goes through; un-pairing drops them all. A declined Face ID says so there
too. An answer's or a card's refusal is never drawn on the row. A row under an
open menu, question or Undo keeps its place (a menu holds it for a minute at
most, because the system may never say it closed). A lead's chat opens on its
tab once, so coming back to it moves nothing. The ages and a menu's hold are
read by a 10 s watch behind the list (`StandingWatch`), never by a clock around
it: the list is drawn again for them only when a word or the order has changed.

At the foot: one row, **Catch up**, with its line. Pinned by
`host/tests/test_phone_agents.py`, `AgentsRulesTests`, `AgentPressesTests`;
pictured by `AgentsPicturesTests`.

## Catch up is one list

A page pushed on Agents (the foot row, the Filter menu, the `catchup` word),
with the Lock-bar title, the time of the last mark under it and a filter (time
window and project). One `LookCard` list under day headings (**Still open**
first, then **Tonight** from 22:00 to 07:00, read until noon, **Today**,
**Yesterday**, the date), newest first, joining the Mac's diary (`log`, asked
with `client.fetchLog(force: true)`) and the sealed `catch_up` pages
(`CatchUpTimeline`, Foundation only). A diary line within two minutes of a
record of the same kind for the same session or card is one row: it shows the
diary's sentence and opens the record. A record row says the question. A row
new since the mark colours its symbol; there is no dot. An answer already sent
is not **Still open**. A row opens the past question, else the agent, else the
card; the next page loads as the list's end comes up. Out of reach, the
notifications this phone saw are drawn above the list.

**I am caught up** is the bar's one button, visible without scrolling: it first
loads the rest, then holds five seconds with Undo (`CatchUpPress`), and writes
the mark (`catchup.cursor.<generation>`, `catchup.at.<generation>`; only ever
forward) on this phone alone. It is offered only over a list read for **Since
last time** with no fresh read running (`CatchUpBar.covers`), and not where
the diary or the records did not load: the lines the phone holds are still
drawn, the missing list is named with the Mac's reason, and Try again is
there. More rows that fail to arrive leave the list as it is. On a filtered
list the button becomes **Show everything**. Reading and marking never answer,
dismiss or clear anything on the Mac. Agents' row counts what is new past the
mark, again on pull to refresh and when the press leaves the bar.

**A past question** is a sheet (`DecisionDetailView`): when it was asked, the
question in full, the answer given as a bubble and how it ended, the card it
was used in, and the other choices. **Change my answer** opens the agent's
chat with the opening written into an empty reply field; it sends nothing. A
card event shows what happened and when, with no answer or status words.

**Both reports** open from the usage page, filled. *Who did the work* covers
the last 30 days, orderable by cost, runs or time; each helper has its plain
role, and the named helpers wear their stage mark, not a face
(`Specialists.face`). *Where time went* covers 7, 30 or 90 days and every
project (`all=1`, where the Mac says `lifecycle_all_supported`; an older Mac
gets one project, chosen on the page, or says it has none). Each draws its one
`FetchedPage` for loading, failing and Try again. Pinned by
`test_phone_catch_up_page.py`, `CatchUpTimelineTests`, `LifecycleReportTests`;
pictured by `CatchUpPicturesTests`.

## Quick decisions walks Done and planned cards one at a time

Needs you offers **Decide on N** in its "…" menu and on its empty page, and
a Dashboard with nothing waiting offers the same, drawn only while there is a
card to decide (`AskRules.decideTitle`); it pushes
`QuickDecisionsView` on that tab's own stack. `QuickDecisions.swift`
(Foundation only, no request) holds the rules and
`QuickDecisionsTests.swift` and `test_phone_quick_decisions.py` pin them.

- **Which cards.** Done cards the Mac offers Review & merge on (or Fix where a
  merge stopped), then planned Backlog cards waiting for START, each group in
  the order the snapshot lists the board. Done reads `PhoneCardSwipe.primary`
  with `CardMerge.reviewMergeOffered` / `fixOffered` and `merge_writable`;
  Backlog needs a plan, is not a scout and passes `PhoneCardSwipe.canStart`,
  the card screen's own Start gate. **Never a card that is already a Needs you
  row** (`decisionItems`' card ids, or `needs_you`, `manual_check_due`, a start
  ask), so nothing is asked twice.
- **One at a time.** The page is titled **Decide** under its own top bar
  (back, the counter `3 of 7`, and "…" with *Open card*, *Approve this plan*,
  *Previous card* and *Next card*; the system bar is hidden and
  `SwipeBackKeeper` keeps the edge swipe). Each card is one scrolling page,
  swiped like pages: the state chip, the title, `project · agent · minutes`,
  the headline; *Left for you to check* (the Unchecked and Manual check lines
  as rows to tick, which send nothing); a stopped merge or review standing open
  in a warning card; then the other parts as rows that unfold in place, a
  planned card's first row opening `CardPlanBody`. A silent Mac is said first
  (`MacSilentCard`). **The bar under the page stays**: *Skip*, which sends
  nothing and on the last card ends the walk, beside the one verb in
  `CardVerbWords`' words. `DecisionWalk` (Foundation only, new each time the
  page opens) keeps the place by card id; new cards join at the end, a card
  the Mac moved without a press is dropped, and a pressed card stays so it can
  be undone or brought back.
- **The verb is the Board's own, taken back for five seconds.** The verb and
  *Approve this plan* go through `CardPress.hold` (Face ID first when away; a
  decline holds nothing), and the held closure, which carries only the fields
  read at the tap, calls `client.enqueueHeld` under the card's scope — the
  Board line button's action and fields exactly (`board_dispatch` with
  `skip_plan_gate` on a planless non-scout, `board_review_merge`,
  `board_merge_fix`, `board_approve_plan`), so receipts, marks, refusals and
  the replay rules are the Board's. While held the bar is Undo; once sent the
  next card comes (swiping on keeps the wait running; a second press sends the
  first). No new action, no new daemon endpoint.
- **A refusal comes back.** The newest receipt of this card *and this
  action*, made during this walk, `refused`, or `stuck` with other words than
  "nothing has changed", takes the card out of the count. In front, the bar
  shows the Mac's words with *Try again*; otherwise the end page lists the
  card and opens it on a press. The page never turns by itself. A refusal is
  taken once, so a Skip after it stands; drawn words are read
  (`readQueueNote`), here and on a check, so no unsent row is left behind.
- **A card counts only while its press stands**: held, or with a receipt made
  since it. Undo on the card screen leaves neither, so the walk takes the card
  back; so does the Board offering another verb (Review & merge that became
  Fix), and the button follows the listing. A card the Board has dropped is
  drawn and pressed as last listed, so a kept card whose plan was cleared
  never sends `skip_plan_gate` from a button that said Start. A declined Face
  ID on *Approve this plan* says *Not approved*, and *Try again* approves.
- **The end.** *All decided* when nothing is left, otherwise *n cards left*;
  the count of presses sent ("You sent 5 to merge,
  started 1 and skipped 1."), how many still wait for the Mac, any refused
  card, and **Done**. Opened with nothing waiting: *Nothing to decide*.
- **The digest** (`QuickDecisions.digest`) is built from what the card
  already carries, every piece optional and tolerantly decoded: the finished
  agent's labelled work report (`Agent.workReport` found by the card's
  `session_id`: Asked, Changed, Verified, Unchecked with its reason), the files
  line from `work_record`, the plan's own Risks section (`card` read), the
  hand-check, the merge and review lines in the Mac's words, `run_figures`
  and `run_health` through `RunFigures.line` and `RunHealthLine.text`. A
  missing piece leaves its section out and blanks nothing. On the page the
  lines under *Left for you to check* and a stopped merge or review stand
  open; every other part is a folded row, except a run the Mac marks as
  needing a look. Every line wraps in full; each row is at least 44pt.
- The plan and the work record are read once when a page appears, by the two
  existing sealed reads, never on the poll.

## The UI audit pass: card verbs, one confirmation rule, the card sheet

6 Dec 2026, `plans/2026-12-06-ui-audit-pass.md` (B-cross), the Mac's rules
on the phone. **Verbs are sentence case** — Start, Done, Refine, Start in a
new tab, Review & merge, Clear; section headers may stay caps.
`CardActionWeight` keeps its rule byte-equal with the Mac's; only labels
moved. **One confirmation rule** outside the card screen: a reversible, expected
verb fires at once; an irreversible one arms and an inline pair takes the
button's place (the swipe's Delete above). The card screen's own rule is
*A card shows its state first*, above. The Board has no row headings: each stage has a thin line with a menu (*The
Board shows one stage at a time*). Pinned by `test_phone_card_swipe.py`,
`test_card_sections.py`, `test_phone_card_hold.py` and
`test_phone_sheet_position.py`.

## The UI audit pass: comm dock, wayfinding, pairing, the link banner

Pinned by `test_cyber_field.py`, `test_phone_top_bar.py`,
`test_phone_menu.py`, `test_phone_remote.py`,
`test_phone_reconnect_display.py` and `test_theme_contrast.py` (6 Dec 2026):

- **Comm's dock.** The chat's field is `MessageField` (*The leads' chat*,
  above). `CyberTextField`'s font is `UIFontMetrics`-scaled, no ceiling, with
  `adjustsFontForContentSizeCategory` on the text view and placeholder; `apply` sets the font only when the caller
  hands in a new one, so UIKit's own rescale stands. The person's bubble is
  prose at the body role; Lead Agents' replies are prose too
  (`MarkdownText`, base 15).
- **Wayfinding.** Board's tab icon is `rectangle.split.3x1`, Menu's
  none (the Menu is behind the mask). The top bar's one label carries the state
  (*The top bar*, above).
- **Pairing.** The screen scrolls. The scanner is the page, then three
  numbered steps, the second naming the QR's route on the Mac (Settings… (⌘,),
  Devices, Phone access on, *Pair a device…*, `SettingsMenuModel.deviceRows`),
  then **Type the code instead**: two fields, Address (`host:port` through
  `HostAddress.check`, 19875 when no port is given) and Code. A camera that is
  denied, restricted or absent leads with typing and offers **Open Settings**;
  the screen reads the permission again when the app returns to the front.
  Each field is at least 44pt.
- **One link banner.** `ConnectivityBanner` (`BrandBar.swift`) is the one
  shape for a banner (the link's standing is the top bar's label
  and panel): an icon, the line at the `meta` role (13pt,
  scaled), a tinted fill, one action. `HeldPictureBanner` offers **Retry
  now** (`PhoneClient.refreshNow`, one check-in; the poll loop's schedule is
  untouched). The banner holds no client, clock or state.
- **Increase Contrast.** `Theme.line` and `Theme.muted` are dynamic colours
  (`Theme.increasedContrast`): under Increase Contrast `line → control` and
  `muted → text`, so `hair`, `rule` and `dim` follow; the token values the
  drift test compares never move.

## Outside the app

What the phone says before the app opens and while it is closed.

- **Lock:** the mask at 92pt on one glass card, "Dark Army", "Locked" and a
  filled **Unlock** wearing the symbol of the phone's own method.
- **Connecting:** "Finding your Mac", the live phase line, three things to
  check (never ticked: the phone cannot know them) and **Try again**. After a
  failed attempt "Your Mac did not answer", the client's own reason and the
  reconnection line, with **Try again** still the button.
- **The scanner goes on.** `ScanGate` sends one code at a time; a refused one
  is not tried again by itself, and **Try again** (only when the Mac did not
  answer) frees it. While the pairing runs the note's place says
  "Connecting…". A glass note over the live picture says what was wrong
  (`ScanNote`, matched against `devices.py`). A payload holds the pairing key
  and is never logged or written.
- **The notification page** (`NotifyAskView`): while iOS has not been asked,
  nothing is asked until **Turn on notifications**. **Not now** is remembered
  for this pairing, and Settings keeps the row that asks.
- **An answer that did not arrive** (`AnswerNotice`): a banner button, widget
  or Lock Screen press that did not land, a locked phone's included, posts one
  local notice per session, "Your answer did not arrive" / "Tap to see what is
  waiting." No ask words, no resend; a later landed press removes it. The
  whole send has 22 s (`PhoneClient.lockScreenBudget`), so the notice is
  posted inside iOS's background window; a send given up there is cancelled,
  and one already in the Mac's mailbox may still be taken. It is
  not banked in the list of notifications. A tap opens the exact question
  where the receipt is known, else the waiting agent.
- **The away reminder** says "Away access ends today" or "tomorrow" from the
  real expiry; its tap (its local identifier, never a `PushRoute` word) lands
  on the Dashboard with the connection panel open (`PhoneLanding`'s
  `connection`).
- **A lost pairing:** the phone forgets its pairing by itself **only on the
  Mac's sealed goodbye** (`docs/transport-contract.md`, *The LAN door is
  sealed*), through the one rule `PhoneClient.forgetOnProof`, or when the
  record has no home key at all. Every other 403, plain or a verb's own sealed
  one, on any read, write, upload or terminal stream, forgets nothing: the
  picture, the caches, unsent presses and the record stay, the address is not
  promoted, the walk moves on and the relay is asked. Proven, `UnpairedSheet`
  is shown once: "Your Mac no longer knows this phone", "New cards you wrote
  are kept. Presses that were not sent are gone." and **Connect again**, which
  forgets the dead record. Forgetting returns the client to idle, so the next
  pairing is not told it is lost. Unproven, the status stays unreachable and
  never `unpaired`; with no relay channel the reason is `DoorRefusal.words`,
  and the connecting page and connection panel offer **Connect again** in the
  plain role. It opens "Connect this phone again?" with **Connect again**
  (destructive) and **Keep trying**, because the pairing may be perfectly good
  and away from the Mac cannot be made again. A landing clears it. The
  terminal pane shows the same words, never the stranger's. Pinned by
  `StrangerRefusalTests`, `PairingGoodbyeTests` and `TerminalFramingTests`.
- **An old Lock Screen card** with somebody waiting says "Last heard … ago"
  and offers no button.
- **Tiles:** small (face, number, "<name> asks"), medium, large (the number,
  the note's time, four 44pt rows, each a link), the circle (number and word)
  and the wide Lock Screen tile ("<name> · how long" and the kind of ask,
  `.privacySensitive()`). Old numbers keep full strength and say "N needed
  you", "Last heard … ago", "Open to refresh", with no buttons; no note at all
  says "Connect your Mac". Tinted and clear tiles carry state in words and the
  ring's shape.

Pinned by `test_phone_outside_app.py`, `test_phone_widget.py`,
`AnswerNoticeTests`, `ScanGateTests`, `NotifyAskTests`, `LiveCardVoiceTests`.
What only a phone shows: the camera, the system's drawing of notifications,
controls, the compact island, tinted and clear tiles, Siri and VoiceOver's
focus on a real Lock Screen.

## A card waiting on a decision

(6 Dec 2026, `plans/2026-12-06-door-cleanup-one-way-park.md`.) A session
that reached a one-way choice (`dark_army_needs_decision`) parks its question
on its card. The tile wears an amber `DECISION NEEDED` line above the title
(the title is never rewritten), the line tag `DECISION` and the spoken part
"decision needed", and the pipeline list the same line; all three read
`decision_due`, composed once by the Mac and decoded tolerantly (absent keys
mean no decision). The card screen shows the question under its state (large
type, or as ordinary text past 200 characters) and the text box in the bar,
sent through the queue as
`board_decision_answer` with `expected_decision_question`, so a late replay
against a replaced question is refused, not misapplied. The box is **absent**
unless the board says `decision_answer_writable`; once answered the card
reads "You answered: …". Answering starts nothing;
the bot paired on the phone link is refused the verb.

**A question with choices is answered with one press.** Where the Mac sends
`decision_choices` (tolerant: absent, unreadable or under two choices means
the text box above), the screen draws its short `question`, folds the whole
text under **Read all of it** where `more` (drawn open where also `risky`),
and the bar holds one button per
choice, the recommended one first, filled and marked "Recommended.", then
**Something else…**, which
opens the box. The phone draws what it is sent and never parses the text. A
press sends the choice's `answer` with the question of the card the buttons
were drawn from, by the typed answer's path: held five seconds with Undo, Face
ID first when away, refused if the question changed. A `risky` one asks "Send
this answer?" (Send / Not yet) first. **One rule for which question is
answered** (`answersParked`): a session's own question or a permission comes
first in the bar, the draft and the send. The page draws the session's
question first too; a permission has no words there, so the parked question
stays on the page while the bar opens the agent.

**An answer that did not arrive says so.** Under "You answered" the card
screen draws `decision_undelivered`, the Mac's sentence, verbatim, with a
button titled by `decision_send_word` (**Send now** or **Send again**; an
older Mac sends none and reads Send again); absent sentence, no line and no
button. Where the Mac sends `answer_unsent` (failed or late, and in Needs you for
it) its state reads "Your answer is stuck". It stays drawn beside an open
session question. The press is `board_decision_answer` again with the stored
`answer`, `expected_decision_question` and `resend: "1"`, and a refusal is
read at the press. Without the mark a kept or replayed first press is refused,
so it never acts as the button (`docs/steering-queue.md`, *An answer on a
card*).

(13 Dec 2026, `plans/2026-12-13-waiting-decision-needs-you.md`.) The parked
card is also a **Needs you entry** on both clients (`decision`, an Answer
beside the question, detail the question, press opens the card), the phone
gets **one buzz per question** (route `needs`, fixed title "A decision is
waiting on you", never the question; `docs/transport-contract.md`, *A route
buzz opens a page*) and the card is a Live Activity subject while its agent
is live. Answering takes the entry off both lists, ends its Lock Screen card
and settles whatever else the card was still live under.

## The phone counts its own use, and the Mac decides

(13 Dec 2026, `plans/2026-12-13-phone-app-usage-analytics.md`.) The phone
holds no analytics key and talks to no outside service. `PhoneAnalytics`
(`PhoneAnalytics.swift`, rules in `PhoneAnalyticsRules.swift`, Foundation
only) keeps short anonymous notes and hands them to the Mac, which passes
each through its one sender (`docs/transport-contract.md`, *The phone's usage
rides a sealed kind*; `docs/analytics.md`).

- **The events** (`analytics/events.md`, *Phone*, lists every one;
  `PHONE_EVENTS` is what the Mac takes). Among them `phone_app_opened`,
  `phone_screen_viewed`, `phone_card_opened`, `phone_sheet_closed`,
  `phone_composer_closed`, `phone_refreshed`, `phone_retry_pressed`,
  `phone_connection_lost`, `phone_connection_restored`,
  `phone_request_failed`, `phone_board_filter_changed`,
  `phone_decisions_closed` (a Quick decisions walk popped: how many merged,
  fixed, started, skipped and left, and its seconds),
  `phone_opening_ended` (one per opening from a cold start or a return: how
  long, which way, where it stuck) and
  `phone_voice_asked` (a Siri phrase's kind, ending and seconds; the one note
  made with no screen in front, so on a locked phone whose app was not
  running the queue file cannot open and the note is lost, accepted rather
  than weaken the file's protection). A property is an enum word, a whole number or a bool.
  **Never sent:** a card id, title, project, session, prompt, typed text, URL,
  address, the batch id or any phone identifier.
- **Screens.** `ContentView` reports its tab, menu section and sheets;
  overlays (`composer`, `needs_you`, `profile`, `usage`, `quick_decisions`,
  `manual_check`) push and pop on appear / disappear. The screen is the top sheet, else the overlay, else the
  menu section, else the tab (`PhoneAnalyticsRules.derive`; `PhoneScreen`'s raw
  values equal `PHONE_SCREENS`; the Queue side is `chief_questions`). The
  leads' chat reports `comm`, the word its tab used; the Agents tab, and the
  Fleet section kept off the Menu's grid, report `fleet`; and the Chief Agent
  tab reports `chief`. `.inactive` / `.background` close the open
  screen and write the queue; the unlock reopens it. A lock's teardown is
  never a sheet close or an overlay pop: notes are made only while the app is
  in front and unlocked.
- **How the app was opened.** Every link a producer builds carries a quiet
  `from=<entry>` (`FleetLinks.tagged`, `Entry`: `direct`, `widget`,
  `live_activity`, `control`, `notification`, `link`); `.onOpenURL` and
  `Push.swift` note it, `appOpened()` reads it once per opening from the
  background or a cold start (a Control Centre glance is not an opening). The
  widget extension still sends nothing: its only change is its URLs. The label
  routes nothing; `PhoneRouter.open` ignores it.
- **The queue** is at most 200 notes, oldest dropped, in
  `Application Support/analytics-queue.json` (`.completeFileProtection`,
  stamped with the SHA-256 of the pairing token, deleted on un-pair, dropped
  on another pairing's adopt). A note is kept only while the last known
  `collecting` is true; the snapshot's `devices.phone_analytics` and each
  reply's `collecting` set it, and false empties the queue.
- **The flush has its own clock** and never touches the poll's (*The poll
  cadence is 4s at home and 8s through the mailbox*): after a live check-in,
  when something is queued, nothing is in flight and 120 s have passed since
  the last attempt (50 queued: 30 s), as its own `Task` on the channel the
  poll last used, at most 50 notes. Failures double the gap up to 15 minutes;
  200 removes what was sent, 413 drops it, 404 (an older Mac), 429 or silence
  keeps it. Not while departed (*A glance is not a reconnect*) and never from
  `backgroundRefresh` or a Lock Screen write, which record nothing.
- **Failures** are noted once per kind and reason per ten minutes, never for
  `state` (the lost / restored pair covers it), 404 or the usage request.
- The panel is untouched. A TestFlight build carries this; it is not part of
  the change that added it.

### Comm's Stop and counter (13 Dec 2026)

While the page is `thinking` and the field and pictures are empty the round
button is Stop: it sends Escape as raw bytes (`CommRules.stopKey`). Past 80% of
the cap the field shows "n / 2,000"; over it the send is refused with
`CommRules.overCapLine`. The Mac counts both at the sealed door as
`comm_message_sent` and `comm_stop_pressed` (`surface: phone`), never the
words. The phrases are in the field's **plus** menu, *Clear chat…* among them,
which asks through a confirmation dialog before `/clear` is sent; "/" in his
empty field lists the Chief Agent's phrases (`docs/comm-composer.md`). The phone
has no command or `@` file completion: the route is loopback-only and off both
sealed doors.

## The local model (`docs/local-model.md`)

The phone chooses and watches the local model; it computes nothing about it.
Every sentence below is the Mac's, drawn verbatim, and every part is **absent
where the Mac sends nothing** (an older Mac decodes `local_model.state == ""`,
`local_models == []`, `local_line == ""`, an agent's `local_model == ""`).

- **A card's model picker** (`CardDetailView`) and **the composer's**
  (`ComposerView`) list the Mac's `models["claude"]`, which now includes
  `local:<tag>` entries, labelled `Local · <tag>` by `Board.modelLabel`
  (byte-equal with the panel). A local choice draws `board.localNote` under the
  picker in plain words. A card's `local:` model sent to an older Mac is refused
  by its store in words.
- **+ Terminal** (`NewTerminalSheet`) draws a **Run on** row for Claude only,
  and only when `local_model.terminal_supported` is true (an older Mac would
  ignore `model` on `spawn_terminal` and start on Claude); the press sends
  `model` (the Ollama tag, `PhoneAdhocTerminal.model`) only when a local choice
  is picked. The arm key includes the choice.
- **The local-model box** (`MacNowView`, off the Dashboard's Mac row) draws
  the section's `headline`, `context_warning`, the two blocks' `words`, the last speed test's
  words and the savings note. No Test speed button: the Mac measures it.
- **A LOCAL chip** (`LocalMark`, byte-equal with the panel's) on an Agents row
  whose agent carries `local_model`, said in the Agents row's one line.
- **A card that ran locally** states `local_line` beside `account_line`.
- A goal-wide "Steps run on" choice is the Mac's alone; the phone sets one
  step's model through its existing card picker.

## A goal's thread is drawn on the card screen

The goal's cards talk on one shared thread on the goal card
(`daemon_goal_thread.py`); the Mac draws it in the card window's MESSAGES tab,
and the phone draws the same posts, **read-only**. Posting stays with the
agents; no action tuple grew.

- **The ask.** The card screen's on-open read is
  `fetchCard(id, thread: card.kind == "goal")`; the query gains `&thread=1`.
  The daemon (`_card_report_for`) then sets `with_thread` on `_card_collect`,
  which adds `thread` as a top-level sibling of `plan` on a **goal card only**.
  The background sweep (`_cards_sync_page`), `AgentDetailView.loadJourney` and
  `QuickDecisionsView` never ask, so none of them gets heavier (the pilot's
  agent sheet reads the goal card too).
- **The shape.** `thread = {available, posts, total, more, reason}`. Each post
  is projected to a closed set: `id, author, author_name, kind, via, text,
  delivery, created_at`. `author` is reduced to `user` / `bob` / `agent`, so no
  session id rides; `card_id` is dropped. Only `via == "goal_thread"` rows
  ride. A failed read says `available: false` and the words "the goal's thread
  could not be read" while the card still answers.
- **The bounds.** At most `PHONE_THREAD_POSTS` (50) posts, the newest kept,
  within `PHONE_THREAD_MAX_BYTES` (200 000, measured on `json.dumps(post)` so
  non-ASCII is counted as the wire writes it). `total` and `more` say what was
  left out; the phone then says the earlier posts are on the Mac.
- **The drawing.** Inside the existing `.thread` section (MESSAGES), above the
  message box, under its own GOAL THREAD heading. `CardSections` did not move.
  Each post shows the writer's face (`PixelMark(character:
  Cast.character(forNickname:)`), name, "posted", time, words and the Mac's
  `delivery` line; the person's own copy reads "You" with no face; a held-wake
  note is quiet grey text. `GoalThreadRule` (`isPost`, `isPerson`, `name`,
  `verb`) is byte-pinned with `panel/Sources/BobPanel/GoalThreadRule.swift`,
  and `Cast.character(forNickname:)` with the panel's, both by
  `test_goal_thread_phone.py`.
- **Fresh while open.** `BoardCard.threadCount` (`thread_count` on the
  snapshot) moving asks `loadFull(force: true)` again, for goal cards only.
- **Older Mac.** `CardFull.thread` is `c.maybe`, every post field `c.value`,
  `thread_count` defaults to 0: an older Mac shows no thread and nothing else
  changes.
- **Counted.** `phone_goal_thread_viewed` (`posts`, `more`), once per card
  open, no words.
- **Doors.** The same `card` read on both sealed doors; a bot with a Read grant
  reads it as it reads `conversation`.

## The new look's shared parts

Step 1 of the iPhone redesign (22 Dec 2026). The parts every later step is
built from, and one page that shows them working: Settings → About → **New
look**. Colours, sizes and type come from
`design-system/phone-look.json` through `enum Look`
(`docs/design-system.md`, *The phone's new look*); a part names no hex value
and no `Theme` colour (`host/tests/test_phone_look.py`). The page takes no
client and no pairing, its data are made up, its switches (Light, Solid bars,
More contrast) are not saved, and its presses keep their own `LookPresses`.
It is counted as the screen `new_look`; a Mac older than this value counts
nothing for it.

| Part | File | States and rules |
|---|---|---|
| `LookColor`, `LookRGBA`, `LookOptions` | `ios/Shared/LookColor.swift` | dark, light and two contrast sets; compiled into the app and the widget |
| `LookType`, `lookFont` | `Look.swift` | six type roles through `Theme.prose(_:weight:as:)`, no ceiling |
| `lookGlass`, `LookGlassGroup`, `lookSheet` | `Look.swift` | glass or solid by `LookRules.solid` |
| `lookDarkPage`, `lookBarsOverDark` | `Look.swift` | a full-screen page that is dark on a light phone too (terminal, full-size picture), its clock included; its bars and notices wear the look of the page behind it, solid in light |
| `.look(.main / .plain / .destructive)`, `LookVerb`, `LookSegments`, `LookTag`, `LookFace` | `LookControls.swift` | 50 or 44 points tall; segments stack at accessibility sizes; a face speaks its name and state |
| `LookTopBar`, `LookPill` | `LookBars.swift` | lead: menu, back or close; pill: needs you, all clear, not sent, away, not answering; zero waiting reads *All clear* and is not coral |
| `LookActionBar`, `LookBarShell`, `lookBars` | `LookBars.swift` | verbs (main, second, a menu of more), holding (Undo), waiting, refused, answers; the shell keeps its place |
| `LookCard`, `LookRow`, `LookOption`, `LookQuestionCard`, `LookEmptyPage` | `LookCards.swift` | solid content; the first recommended option is filled; a chosen one wears a check and the others step back; *Something else* is hidden without `writeOwn` |
| `LookPresses`, `LookUndoBar`, `lookAsk` | `LookPress.swift` | below |

**Glass.** Only bars, sheets and menus are glass, with at most two bars and one
sheet on a screen, grouped in `LookGlassGroup`; content is solid and glass is
never drawn on glass. Real glass needs iOS 26. On iOS 17 and 18, under Reduce
Transparency, and with *Solid bars* on the same shape is filled
`bar` (or `needsFill`) with a 1pt `line` edge; under Increase Contrast it is
solid with a 1.5pt edge, and cards, options and every button but the filled one
take that edge too. Inside another glass part a flat `glassFill` is drawn.
Coral is for Needs you alone, and coral glass lies on `needsFill` rather than
`glassSmoke` (light's white smoke washed it pale under white words). A
destructive button sits on opaque `raised`. A
sheet is glass at half height and solid `canvas` at full height, with a
grabber. The new parts move nothing: a change of state is a fade, and none
under Reduce Motion.

**One filled button per screen.** `.main` is the one filled green button, and a
recommended option counts as it. Which verb that is stays `CardActionWeight`'s
decision. The page's gallery of buttons and bar states is the one place that
draws several.

**Taking a press back.** A press that can be taken back waits
`PhoneUndo.seconds` (five) with Undo, on `VerdictHold` in an instance of its
own (`.shared`'s screens drop every held id they do not know). A press that
expires within ten seconds is sent at once; a different press sends the first
at once, while the same one pressed again replaces it unsent; leaving the
foreground sends what is held (`LookPresses.shared.flush()` in `BobPhoneApp`). A press that cannot be taken back asks once in a
half-height sheet (`lookAsk`) with the destructive button and a filled button
that keeps things; swiping the sheet away keeps. Allow, Deny and the existing dialogs are
unchanged.

**Still to come:** the message field in a
`LookBarShell` (step 7) and light across the whole app (step 12).

**Pictures.** `tools/phone_look_pictures.py` draws the page on a simulator
made for that run and removed after it (`gate.sh simulator-own`,
`docs/machine-load.md`, *A phone of your own*; `--device` names the model to
copy), in glass, solid, stronger contrast and the largest text, dark and
light, and writes each beside its drawing. Each test sets the last two on its
own window (`LookVariant.dress`, which also enlarges `Theme`'s fonts while a
large window is up); the tool changes no setting of the simulator. With `--coverage <map.tsv>` it takes
no picture and names every drawing that has no light one.
