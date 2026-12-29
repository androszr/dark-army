# The Library and the Autopilot page

Part of the Mac window's contract (`docs/panel-window-contract.md`).

## The Library

The sidebar's **Library** draws `LibraryView` in the wide pane: three `PageSplit` columns (sources, list,
reader) over `LibraryState`, which `PanelView` holds unobserved; the page and the toolbar's line
(`PageWatch`) observe it, so a keystroke or an arrow never redraws the panel.

- **Sources.** *Waiting for you* (**Plans to approve**), **Plans**, **Scout reports**, **Knowledge**, **Hard
  rules**, **Magpie links**. A count shows only where it is known. Under 900 points of content the sources move to the toolbar's menu; under 620 the list
  stands above the reader. The choice is remembered (`library_source`).
- **Waiting first.** A plan waits by `LibraryRules.waits` (byte-pinned with the phone). *Plans* opens with the
  waiting group (three, then *Show all*), then one group per project (eight, then *Show all*); a waiting plan
  is never listed twice. A waiting card the list does not carry is built from the card, so it never vanishes.
  Scout reports carry one quiet row naming the waiting plans. The sidebar's project choice narrows everything.
- **Reading a plan.** The text is read from its file once (`PlanDocument.load`), never through `/api/plan`;
  the hash is of that same whole text. A missing or too large file is refused by name.
- **Approve the plan** is the one filled button, offered only where the board says `plan_approval_supported`,
  the card still waits and its plan is the file on screen. It is held five seconds with Undo (`LookPresses`),
  checks the card again at the send and sends nothing when it moved on.
- **A report** is titled by its answer, the question under it; the reader draws Answer, Why, the follow-ups
  (**File as card** into Prep, the same create token on a second try) and Confidence over the full text.
- **Reads** happen when a source is opened, on **Refresh** (⇧⌘R), after the page's own presses, when a card
  attaches a report and when a silent link comes back. No timer. Refresh, the link's return and a refused
  approval also re-read the chosen plan or report; the old text stays until the new one arrives.
- **Knowledge** (`LibraryNotes.swift`) lists the notes of the projects on show, one group each, read one project
  after another; every read, choice, draft and press is keyed on the project's root, and one failed read says so in
  its own group. **Confirm** (⌘↩) and **Mark as archived** are held with Undo and ask `KnowledgeLoad.mayWrite`
  again when they leave. **Edit** is in place: ⌘S sends at once, a refusal keeps every word, Escape leaves the edit
  and nothing else, and changed words are kept for that note until the app quits.
- **Hard rules** lists the projects with the daemon's sentence; with one project there is no list and the page takes
  the width. *Only asked for* stands first, *Left to judgement* and *Other* are folded with their count, the line
  about 400 rules is last. **Ask for a check** (⌘↩, held with Undo) files one Prep card for the rules in words only,
  up to twenty named; its create token is made of the project and those rules, so a second press files nothing new.
- **Magpie links** (`MagpieLinks.swift`) draws the daemon's `magpie` section and sends nothing: a failed link says
  "Send it again from your iPhone.". Only a web address is opened, by `LibraryFiles.openInBrowser`. The project
  choice does not narrow it.
- **From elsewhere.** Settings' two rows, a card's, the composer's and a goal's *Hard rules* bring the main window
  forward with the Library at that source (`AppDelegate.openLibrary`); the project stands in the search field with
  a × and the sidebar's choice is left alone.
- **A window of its own** (⌥⌘O, a row's right-click, the reader's ⋯) shows one item through the page's own reader,
  with its own `LibraryState`, the same press ids and create tokens; a press that landed in one is read again in
  the other.
- **Never blank.** A project with no plans or reports draws the page's empty page; narrowing chooses the
  first row again. A report that failed its shape check says *unchecked* on its row and reader head.
- **Keys.** ↑ ↓ choose in the list, Space scrolls the reader, ⌘↩ presses the filled button, ⌥⌘C copies the
  path, ⌥⌘O opens it in its own window, Escape ends typing, then clears the search, then goes back. ⌘↩ waits while the Needs you list, Find
  anything or the floating column is drawn over the page. ⇧⌘R, ⌘↩, ⌥⌘C and ⌥⌘O stay with a text field and a hosted
  terminal (`WindowCommands.pageKeys`).

## The Autopilot page

`AutopilotPane` is a `PageSplit` without sources: the goals, and the chosen goal or *Lessons for every pilot*.
`AutopilotPageState` holds the list and the goal as two `Fetched`, so either may fail alone, and is observed by
the page and the toolbar's line only.

- **The list.** *Needs you*, *Running*, *Paused* (also a loop whose week ended and a goal not started) and
  *Finished* (`AutopilotRules.groups`). A goal is under *Needs you* when `NeedsYou` holds an entry for its card,
  one of its steps or a session on them; nothing else decides it and nothing here adds to the coral count. The
  chosen goal stays chosen when the groups change. The sidebar's projects and the search narrow the list.
- **What needs you.** The goal's entries of Needs you, drawn by `AskCard(from: .goal)`: a question and a
  permission are answered in place through `AskPresses`, every other entry opens. Then the daemon's own needs
  whose card has no such entry, so nothing is listed twice. One button is filled, the first need's, and ⌘↩ presses
  it unless the first need is a question. **Fix with an agent** asks once and posts `autopilot_fix`; it stands
  under *Trouble* when no need offers it. **Keep going for a week** posts `board_loop_renew`.
  An answer that was not sent stays under *Needs you* after its question left (`AskPresses.kept`).
- **Pause, Go on and Start** (a goal's ⋯ and its right-click; *Go on* also on a paused goal's need, *Start* also
  beside the title of a goal never started, where the board would offer it) are the board's move back
  to Backlog and Start. Both are held with Undo, under the board's press ids, and look the goal's card up again when
  the wait ends: a goal that finished or moved sends nothing and says so. A refusal stands under its button.
- **Steps** are `GoalMap`'s; a step's review, risk and recap unfold behind its chevron and the row opens the card,
  an old Done card read whole.
- **Reads** happen when the page opens, on Refresh, when the choice changes, after its own presses and every 15 s;
  a goal's card reads every 20 s. Both stop while the window is hidden.
- **Lessons for every pilot** (`PilotLessonsEditor`, `docs/pilot-lessons.md`) also opens from the Library's *Pilot
  lessons* and from the old Settings words (`SettingsHomes.isPilotLessons`). An unsaved text outlives the page.
- **A goal's card** (`GoalMissionBand`, in the card window and on the agent's page) draws the same read with a state
  of its own: the numbered steps, the first need, *Now*, *Done*, *Ahead* and *Done when*. It answers its steps'
  questions; the goal's own agent asks on the page it stands on.
