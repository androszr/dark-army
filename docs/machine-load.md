# What is loading this Mac

A measured account of what slowed one 16 GB, 8-core Mac on 29 November 2026,
the non-code steps that clear it, and the one command that proves before and
after. Read-only: Dark Army changes no Spotlight, launchd or Chrome setting;
the person does the steps below.

## The plain answer

The code editor was **not the dominant load**. VS Code was 22 processes using
about **3.6%** of the processor and 1.35 GB of memory in total. It is real,
and it is last on the list on purpose. Closing the editor alone will not cure
the sluggishness, the typing lag, the slow card starts or the slow panel. The
tool in `tools/machine_load_probe.py` exists so that each step below is a
number, not a feeling.

## The reading of 29 November 2026

Taken by `ps`, `vm_stat` and `sysctl` while the lag was being felt:

- Load average **18.4 on 8 cores**; 16 GB of RAM with **4.34 of 5 GB swap**
  in use.
- `mds_stores` (Spotlight's indexer) at **128%** CPU.
- `rabbit-agent`, a third-party background agent started from
  `~/.rabbit-agent`, at **99%**.
- `StorageManagementService` plus `ApplicationsStorageExtension` (the storage
  scan System Settings starts) at about **108%** together.
- Chrome at about **3.1 GB** resident.
- Six `claude` command-line processes at about **1.8 GB**.
- Dark Army itself at **9-10%** CPU and 240 MB.
- VS Code: 22 processes, about **1.35 GB**, about **3.6%** CPU; its main
  process had been up 62 days.

## The reading on the day the plan was implemented

Later on 29 November 2026, `python3 tools/machine_load_probe.py snapshot`
(abridged to the lines that matter):

```
load: 8.28 6.13 5.89  on 8 cores
swap: 4320.75 MB used of 5120 MB
memory: 16.0 GB installed; free 60 MB, active 4801 MB, compressed 3556 MB; pageouts 4545942
family Other agent: cpu 98.8%  memory 10.3 MB  processes 2
family Storage scan: cpu 86.4%  memory 85.8 MB  processes 3
family Chrome: cpu 31.9%  memory 3204 MB  processes 32
family Dark Army: cpu 26.5%  memory 385.7 MB  processes 2
family Assistants: cpu 24.5%  memory 744.2 MB  processes 4
family Spotlight: cpu 1.3%  memory 173.6 MB  processes 6
family VS Code: cpu 0.8%  memory 1511.9 MB  processes 18
```

The picture moved but the conclusion did not. The Spotlight re-index had
finished (1.3%), the load had fallen to about 8, and `rabbit-agent` and the
storage scan were still pinned. VS Code was under 1% CPU. **The ranking below
follows this newer reading**; Dark Army's 26.5% was a burst while the test
suite ran beside it, and its steady figure is the 9-10% above.

## The probe

```bash
python3 tools/machine_load_probe.py snapshot --json before.json    # one reading
python3 tools/machine_load_probe.py watch --seconds 60 --json after.json   # an average
python3 tools/machine_load_probe.py compare before.json after.json
```

It prints `load:` (three averages and the core count), `swap:`, `memory:`
(including `pageouts`, which only ever rises when the Mac is paging), the top
twelve processes by CPU and by memory, and a `family` line each for Spotlight,
Storage scan, VS Code, Chrome, Assistants, Dark Army and Other agent (anything
else is `other`). `compare` prints the signed change of each. It reads
`sysctl`, `vm_stat` and `ps` only, sends no signal and walks no folder.
The readers drop `LC_ALL` and set `LC_NUMERIC=C`, so a comma-decimal Mac reads
like CI (`8.91`, never `8,91`); `test_machine_load_probe.py` pins it.

## Rules that keep Dark Army quick

Each was a measured cost on 26 Dec 2026, and `host/tests/test_speed_rules.py`
holds each, so a card cut earlier cannot bring one back in a clean merge. When
taking `main` in conflicts with one, keep `main`'s side and fit the card to it.

- **Nothing endless is animated by SwiftUI.** `repeatForever` and a fast
  `TimelineView` lay the whole window out on every frame, however small the
  piece: 45% of a core with the window open, for a dot and a glow. A
  decoration goes through `LayerLoop`, which the window server plays; a clock
  ticks as often as what it draws changes, at most twice a second. The four
  files with a faster clock are listed, with the reason, in the test.
- **A card that did not change is not redrawn**, in the Queue as in every
  column (`BoardQueueCell.equatable()`, and `columnPlaces` answers a queued card
  at once so comparing stays cheap). Without the check, one changed card on a
  board of 828 cards with 20 queued redrew all 20 queued lines: 1,955 million
  instructions against 707 with it (29 Dec 2026, lines view).
- Epics hidden, measured (29 Dec 2026, one Mac, one run, 828 made-up cards in
  the live board's proportions, optimised build, millions of instructions,
  shown then hidden, best of three). Lines: open 7,780 and 2,681, ten scroll
  steps 8,931 and 5,919, one card changed 935 and 639. Columns: open 4,440 and
  3,183, scroll 442 and 334, one card changed 498 and 345.
- **A far tray is empty space.** Every lazy stack costs something on every
  scrolled frame, however far away, and the board has one per epic tray. A
  tray of closed lines more than a screen away is `NearbyLines`' blank of
  exactly its height. **A drawn tray stays while one project is chosen**, and
  leaves otherwise: with one project the whole length down, up and down again
  is 3,477 / 2,177 / 2,815 million instructions against 3,595 / 2,416 / 3,089
  where trays leave; with all projects shown, kept trays made a long scroll
  down 90,136 against 69,747 (30 Dec 2026, scratch builds). The Queue comes in
  fives (`BoardQueueRow.trayLines`): a project's whole line in one step was
  1,423, in fives 704. On a board of 796 cards and 105 epics, in instructions:
  opening Backlog 56% cheaper, clearing a search 54%, a scroll step 36%. The
  Queue's lines too, but once drawn they stay, however many projects are
  shown: on a board of 828 cards with 20
  queued, opening again cost 2,960 million instructions against 4,276 and
  switching project 3,937 against 6,000; leaving again made ten scroll steps
  2,845 against 2,283 (29 Dec 2026, scratch builds).
- **The board's type stays short.** Every view property is spliced into one
  nested generic type, which the Swift runtime reads from its name at the first
  opening: 175,898 letters made that opening 8,445 million instructions against
  6,835 before the redesign (30 Dec 2026, 828 cards, lines, one project). Six
  `AnyView` boundaries in `BoardView` make it 2,786 letters and the opening
  6,790 to 6,831. A wrapped place always holds the same type.
  `BoardVisibleTests` holds the length under 20,000.
- **A custom layout answers for its alignment.** `BoardBeside` and
  `ShipLayout` return nil; SwiftUI's default measured the whole Board to
  answer.
- **A refused press waits for a change.** A held Review & merge press is tried
  again when its project moved, or after 60 seconds, not on every pass.
- **Git is asked once per change.** The merge lanes remember branch tips by the
  repository's fingerprint: 1,150 git processes a minute became 26.
- **A cache holds more than the board.** `PriorityShop.make_room` keeps the cap
  at twice the cards; a smaller one rewrote its file 2,500 times a minute.
- **An index never holds what every pass moves.** `lifecycle_span_join` held
  the end of every open span; 91 open reviews rewrote about 110 pages every
  5 seconds, 94% of the 0.3 MB/s Dark Army wrote all day. See
  `docs/lifecycle-timing.md`.
- **The map's clock draws only what flies.** `FleetMapPane` has a still layer,
  a moving one and the stations over it; in one they were all drawn again
  30 times a second, 23% of the window's work.
- **A closed Settings window is empty**, and the list published for Lead Agents
  is looked at 2 s after a setting moved but 15 s after any other live update.
- **On the phone, a clock never stands around a list.** A `TimelineView`
  that encloses a `List` whose rows hold clocks of their own locks SwiftUI's
  layout on every update. How often it ticks does not matter: Needs you had
  one 5 s clock, and with 11 made-up entries the tap took 10,199 ms and every
  answer from the Mac 4,515 ms; with the clock beside the list the tap from
  a drawn Dashboard took 168 ms and an answer 9 ms (30 Dec 2026, simulator,
  optimised build). The clock stands
  behind the list and writes state only when what it reads has changed
  (`StandingWatch` in `NeedsYouView.swift`). A fixed start in place of `.now`
  does not help. No page is an exception. Agents' one clock was a 10 s one and
  its rows hold none but the line shown during a pull, and that was enough:
  with 22 made-up agents, 11 s pulled and at rest took 32,726 million
  instructions with the clock around the list and 336 million with it beside,
  and an unchanged answer while pulled 2,228 and 25 million (31 Dec 2026,
  simulator, optimised build; three fresh starts after, two before). The first time the line appears in a freshly
  started app is still heavy, 3,268 million before and 2,350 after; a second
  appearance took 2,378 and 232. That the rest is a one-off first draw is an
  inference from those two readings, not profiled. A view body count does not
  see this fault, so instructions are counted:
  `PhoneInboxTests.testMixedListRendersAtAccessibilityXXXL` for an unchanged
  answer on Needs you, and
  `AgentsListDrawnTests.testAnAbandonedAgentAndAnAbandonedLeadReachADrawnRow`
  for an Agents list pulled a second time.
- **A quiet phone check-in is one short line.** Moving figures travel together
  twice a minute and a board that did not change is not prepared again: under
  300 bytes quiet, under 70,000 for one changed agent
  (`test_phone_board_delta.py`; `docs/transport-contract.md`, *The figures
  beat*).
- **A long page builds what is near the screen, and asks about the whole board
  once a pass, never once a row.** The phone's page for choosing cards built
  all 615 rows and walked the board for each: with 615 cards in Prep, mounted
  alone, it took over 3.5 s to open and about 1 s of main thread for a check-in
  that changed nothing on it, against at most 140 ms to open and 30 ms a
  check-in. Pushed over the real Board the same check-in costs about 100 ms
  (1.1 s before), mostly the Board behind (30 Dec 2026, simulator, optimised
  build; `BoardSelectView.swift`). Each row is redrawn only where its facts
  changed. Held by counts, not a stopwatch:
  `BoardStageScreenTests.testFourHundredCardsBuildOnlyWhatIsDrawnAndTheListEndsAtTheLast`
  on the phone, not by `test_speed_rules.py`.
- **A sort asks each row its question once, before sorting.** The phone's
  Search asked both titles inside the sort's comparator: with 996 made-up
  cards, about 40,000 times a letter. Asked once, a typed key went from 38 to
  24 ms of the main thread and from 388 to 121 million instructions; *Show
  all*, which now builds only the rows near the screen, from 592 ms and 1,004
  rows to 41 ms and 15 (31 Dec 2026, simulator, optimised build, three fresh
  starts). Held by counts, not a stopwatch:
  `SearchRulesTests.testTitleMatchesComeFirstThenNewest` and
  `TabsPicturesTests.testALockWhileTypingInSearch` on the phone.
- **The panel suite is split and its windows stay hidden**, below.
- **The phone's chat holds to the same rules** (30 Dec 2026). A message row
  (`ChatRow`, `ios/BobPhone/CommChatView.swift`) is drawn again only when
  something it shows changed, so **a new thing a row draws goes into
  `ChatRowFacts`**; and its lights run on the phone's `LayerLoop` and rest
  out of sight. Before, on a long made-up chat (Mac simulator, optimised
  build, millions of instructions): a check-in that changed nothing 754, and
  3,169 with earlier messages open; five seconds of an agent working with
  nothing arriving 1,308; Chat to Queue and back 16,769. With both repairs:
  202, 753, 298 and 3,779. Opening a chat and scrolling it did not get
  faster. `ChatHoldsStillTests` counts the rows drawn and the clocks woken.

- **The Mac's chat holds to them too** (31 Dec 2026). A message row
  (`ChatRow.swift`) is drawn again only when something it shows changed, so
  **a new thing a row draws goes into `ChatRowFacts`**; a new turn is read
  from the person's last words on, not from the start of the conversation
  (`CommChat.grown`); and the chat opens on about the last hour, older
  messages one press away. On one long day's conversation (1,405 turns, 285
  bubbles, 30 drawn, optimised build, millions of instructions, medians of
  seven): a tool step 785 to 112, a new message 824 to 208, a tool step while
  an agent works 1,618 to 727. What is left of that last one is SwiftUI's own
  update of the window, not the working line (removing the line did not remove
  it). `CommChatRedrawTests` counts the rows drawn and the turns read.

- **The Mac's programs are listed through `process_table` alone.** psutil
  holds the interpreter lock while macOS answers, so every other thread stood
  still with it.
- **A card that did not change is not prepared again for the panel**
  (`held_board.py`): one card moved, one card encoded.
- **A chore asks once per folder, never once per card or session.** Each
  file question gives the interpreter lock away, so with busy helpers a
  chore's cost is about its number of questions. The scratch sweep lists each
  transcript folder once, the finished-cards list runs under the picture's
  folder memory, and readiness walks a project only for a test file a rule
  names.
- **A memory never covers a check that decides whether something may run or be
  deleted.** Readiness puts it round its card filter alone, not round the
  script checks; the sweep's index lives for one pass and still asks by name.
- **Two heavy chores never share a minute**: the timer chores (the scratch
  sweep, a readiness measurement) take `_chore_turn`; a person's press never
  does.
- Before and after those three, one trial on made-up data in this Mac's
  proportions (31 Dec 2026), back to back. The counts are the measure; seconds
  with two busy helpers swung from run to run with the Mac's own load.

  | Chore | File questions | Database reads | Seconds, quiet | Seconds, two busy helpers |
  |---|---|---|---|---|
  | transcript search, before | 103,115 | 0 | 0.38 | 25.6 (a twentieth of the folders) |
  | after (two runs) | 9,397 | 0 | 0.26, 0.25 | 1.2, 3.2 |
  | finished cards, 285 of 1,100, before | 7,411 | 292 | 0.07 | 19.5 |
  | after | 118 | 8 | 0.03, 0.02 | 0.1, 8.4 |
  | readiness of one project, before | 15,334 | 1 | 0.07 | 2.9 |
  | after | 748 | 1 | 0.00 | 0.1, 3.1 |

- **The wait for a card folder's setup script was measured and left alone.**
  It shows in the CPU ledger (4.8% of busy stacks) because the ledger counts
  what the kernel calls running, and a timed wait checks up to 20 times a
  second: it uses 0.04 to 0.23% of a core, holds no lock, and with one or two
  setups under two busy helpers the loop's lateness could not be told from
  none. Judge a wait by processor time and lateness, not by its share.
- **A freeze is written down**: `loop.late` (how late the daemon loop woke),
  `lock.late` (the CPU sampler's own wait) and `loop.stood_still`, with one
  log line from a second (`stall_watch.py`). `loop.late` high with `lock.late`
  low is the loop's own work; both high, the lock was held.
- Read 30 Dec 2026 on the running app: waits up to 4.4 s for a tiny request
  and 6.6 s for the whole picture. Two pauses were caught in `psutil.pids()`,
  which stood another thread still for 589 ms of a 570 ms call (140 ms with
  the lock released). Not proven: why macOS was slow, or that the two longest
  pauses had this cause.
- **The live picture asks the disk for nothing.** Each file-system call on the
  daemon loop gives the interpreter lock away, and with busy helper threads the
  loop waits up to 5 ms to get it back. Enrolled folders are remembered
  (`_enrolled_paths`, refreshed off the loop with the checklist) and the three
  ledgers answer from the held parse while the picture is drawn
  (`paths.ledgers_held`). A gate reads neither: it looks at the disk afresh.
  Held by `test_one_picture_asks_the_disk_for_nothing`.
- **The readable copy is written on a helper** (`ApiServer._state_pretty`): the
  indenting writer is pure Python. The board goes by reference, because it is
  never edited in place; every other section leaves the loop as text.
- Before and after those two, one Mac, 31 Dec 2026, made-up data, back to back
  while it was busy, so compare the columns (median ms, longest in brackets).
  File-system calls in one picture: 74 before, 0 after.

  | Busy helpers | 0 | 1 | 2 | 3 |
  |---|---|---|---|---|
  | picture, before | 0.7 (1) | 353 (463) | 527 (724) | 373 (1,757) |
  | picture, after | 0.3 (1) | 0.3 (0) | 0.3 (0) | 0.3 (0) |
  | picture and frame, before | 4.5 (63) | 208 (416) | 487 (692) | 795 (1,257) |
  | picture and frame, after | 3.7 (56) | 1.8 (19) | 1.9 (28) | 1.9 (3) |
  | loop waits during the readable copy, before | 2 (57) | 229 (432) | 636 (872) | 315 (1,088) |
  | loop waits during the readable copy, after | 4 (41) | 18 (30) | 25 (61) | 33 (85) |

  Not proven: that these two explain every second of the longest freeze
  (6.4 s), when several jobs ran at once.

## Two test runs at most

Whole test runs take turns on one Mac: `tools/suite_lock.py` holds an exclusive
`flock` on a place while a run goes. Since 26 Dec 2026 there are two places, so
two big runs of different kinds may go side by side; before that, one run held
the line at a time. A card's run of any of the three suites may instead go to
another Mac the person has added: `docs/testing-machines.md`.

```bash
cd host && python3 ../tools/suite_lock.py -- .venv/bin/pytest -q -n 8 -p no:cacheprovider
cd panel && python3 ../tools/suite_lock.py -- sh -c 'swift build --build-tests && python3 ../tools/panel_tests.py'
```

A whole run also counts and times itself against the test budget
(`docs/test-budget.md`).

- **Why eight workers.** Measured on 7 Dec 2026 with `-n auto` (18 workers on 18
  cores): the full host suite took 60 s wall but 413 s of CPU (211 s user, 202 s
  system), about seven cores busy, and the load average peaked at 9.6. The suite
  cannot keep more than about seven cores busy, so the other workers were pure
  contention once a second suite started. Eight is also the count
  `docs/ship-efficiency.md` measured the xdist speed-up at. It is one literal in
  the briefs, `gate.sh`'s callers and the docs; do not compute it. CI keeps
  `-n auto`: its runner is its own machine.
- **The panel suite is eight processes, not one.** `tools/panel_tests.py` gives
  each test of the built bundle to exactly one of eight `xctest` processes.
  Measured on 26 Dec 2026: 305 s for 3072 tests one after another, 41 s so.
  196 tests, the ones that open a window and wait for it to settle, were nearly
  all of it, and waits can overlap. Nothing is skipped or retried: the run is
  red unless every listed test reported exactly one result.
  `panel/Tests/slow-tests.json` (seconds of the slow tests) only balances the
  processes; `--write-times` renews it. CI keeps `swift test`, one process in
  order, so both ways of running stay proved.
- **Test windows never stand on the screen.** `panel/Tests/QuietWindows`,
  linked into the test bundle alone, tells the window server to keep each test
  window under the desktop picture, with no opening or closing fade.
  `DARK_ARMY_SHOW_TEST_WINDOWS=1` shows them, to watch a test.
- **The test process compares views at once.** The same module sets
  `AG_ASYNC_LAYOUTS=0`. SwiftUI otherwise builds a view type's comparison plan
  in the background and redraws the view on every update until it is ready,
  so on a busy Mac a redraw count failed for no fault of the view. The app is
  not affected. `AG_ASYNC_LAYOUTS=1` turns it back for a look;
  `testTheFirstFrameIsAlreadyCompared` then fails.
- **Kinds.** A run is `host` (says `pytest`), `panel` (`swift build`,
  `swift test` or `panel_tests.py`) or `phone` (`xcodebuild`, `simctl`, a simulator; an app build
  too), read from the command. A command that says none of them or several, the
  look pictures (`phone_look_pictures.py`) and the phone's release build
  (`phone_archive_check.py`) are unknown and go alone. A ticket carries the kind
  and so does the holder line.
- **The places.** The first is `<lock>`, the second `<lock>.2`. Phone and
  unknown runs use only the first, so two phone runs (one simulated iPhone)
  exclude each other by the kernel lock alone; host and panel runs take the
  second when it is free and Settings is at 2, else the first. A place is in use
  when the kernel says an exclusive lock is held on it (`F_GETLK`, which takes
  nothing, so a program paused while asking holds no place; a shared `flock`
  only if that cannot be asked). A run chooses and locks under a short
  `flock` on `<lock>.turn`, reading the live tickets first and the places
  second. A run that has not had it for 60 s (`TURN_HELD`, from its first
  failed try since it last did; until then it only freshens its ticket and
  still tries every second) looks without it and then takes **both** places:
  the first, then the second, neither of them waited for, or neither is kept.
  It goes alone, its holder line in the first (`kind` empty) and the second's
  file emptied, so a look that finds both in use and the second's line empty
  reads one run. Nothing can start beside it, and a paused program that wakes
  in the middle of its old look can take neither place. A second place or turn lock that cannot be opened, a read-only first
  place or no queue folder make a run unknown: first place only, and alone.
- **The start rule.** Nothing going: it starts, whatever the Mac is doing.
  Otherwise it waits for one of these, in this order: a merge is being tested
  (an ordinary run only, *A quiet Mac while a merge is tested*); two runs are going;
  Settings allows one at a time; either run is of an unknown kind; both are the
  same kind; the Mac has no room. For each live waiter ahead, if it may start
  this one waits; if it may not and can use only the first place, that place is
  kept for it, so a later run of another kind passes into the second place but
  never takes its turn. The merge check's `--front` tickets still go first, and
  a passer does not reset the turns front and short runs take with a waiter
  (`<lock>.last`, `docs/card-worktrees.md`, *The merge's place in the queue*).
- **The guard.** A second run needs: the 1-minute load under 0.8 of the cores
  (14.4 of 18), memory pressure normal (`kern.memorystatus_vm_pressure_level`
  1), at least 45% of memory free (`kern.memorystatus_level`) and a minute since
  the newest start. A figure that cannot be read is no room. Swap is not used:
  most of it stays in use here while pressure is normal. 45% because an app
  built from nothing took 27 points of free memory. The guard can only bring
  back one at a time, never stop the line.
- **The setting.** `suite_parallel` in `preferences.json` beside the lock,
  Settings, Board, *Big test runs at once*, 1 or 2, shipped at 2, read at every
  look: a change counts for the next run and needs no restart. No file or no key
  is 2; anything but the number 1 or 2 is 1. Lowered while two go, both finish.
- **Old copies** in card folders take only the first place and know no kind,
  guard or setting, so an old copy can start beside any new run in the second
  place; only two phone runs never go together. A copy from 26 Dec 2026 that has no
  `TURN_HELD`, as a **waiter**, is still held up by a paused program until that
  one moves or its own time runs out; its ticket goes stale, newer copies pass
  it, and it returns to its place. As the **paused one** it is safe: it cannot
  take a place while a passing run goes, unless it is paused in the instant its
  own probe holds a shared lock, where the old hang remains for that copy.
  Copies from before 26 Dec never use `.turn`, take the first place only and are
  shut out by the kernel while a passing run goes. A holder line without `kind` is read by its label
  (`pytest*` host, `swift` panel, the rest unknown), and a dead pid is unknown.
  An old copy's phone run keeps its 900 s limit and counts as unknown, so no new
  run joins it.
- **The lock file and its holder line.** Each place holds one JSON line
  (`pid`, `label`, `kind`, `since` in epoch seconds, `began` as a float,
  `cwd`, `use`: `review`, `tests` or `build`, for the page of testing Macs;
  `slowable`: this copy leaves slowed time out of its limits). A front
  run's line also says `"front": true` and a short-lane build's `"short": true`.
  The line is never cleared, so it counts only while its `pid` lives. The path is
  `$DARK_ARMY_SUITE_LOCK` when set, else `~/.dark-army/heavy-suite.lock` (not
  `$TMPDIR`, which a sandboxed session can see differently, splitting the
  machine-wide lock into per-session ones). No descriptor is inherited, so
  the suite's own processes never hold it. The line stays after its run, so a
  reader checks that the pid lives. Dark Army reads the tickets and both lines
  (`suite_line.py`) to know an agent is waiting here, and never takes a lock.
- **Turns: first come, first served, except the merge check.** Its suites pass
  `--front`, which nothing else may; their place and the turn building cards
  keep between two of them are `docs/card-worktrees.md`, *The merge's place in
  the queue*. The kernel locks still decide who runs;
  a run that comes back stands where it stood (*A slow line is never a
  failure*); a ticket only decides who may ask for one, so a bug in the tickets can cost
  order and never lets more than two runs in. A waiter holds a `flock`ed file
  `<time_ns>-<pid>` in `<lock>.queue/` that says its kind and folder, touches it each
  second and looks once a second. A dead waiter's ticket is
  removed; one silent for 60 s (a suspended process) is passed over, and stays
  where it is. One suspended **inside its look** holds `<lock>.turn`: the runs
  behind it each wait their own 60 s, then go one at a time in ticket order
  (without the lock the order of two waiters can slip by one, the number going
  cannot), each freeing its place about 2 s late because the record waits that
  long for the lock. The paused one keeps its ticket and runs once when resumed.
  **Not covered:** a program paused after it has locked a place is a run going,
  and nothing tells them apart from outside: runs behind it say the line is
  held up and wait until it moves or ends, or their hour runs out (exit 75,
  place kept). Paused while writing the record is passed the same way. A
  newcomer
  finding a free lock and live tickets queues behind them. No folder or no
  permission: one line says so and turns are taken without order. A card folder
  cut before this keeps its old copy of the tool: it shares the lock safely, but
  its runs are not watched and it may give up after 15 min. The 15-minute rows
  of 23 and 24 Dec were not old folders but the merge check's own
  `--timeout 900`, since removed.
- **The wait line.** A run that has to wait prints
  `suite lock: waiting for another suite (pid N, label, since HH:MM:SS, Nm Ns ago), N ahead of you: <why>`
  on stderr, naming the earliest run still going. It repeats it every 60 s as
  `still waiting for ...`, and sooner (at most every 10 s) when the reason
  changes, and says
  `acquired (label) after Nm Ns` when it gets in. A run that looks without the
  turn lock says once `suite lock: another program has held up the line for
  over a minute, so runs go one at a time`, and that is the reason in its wait
  line in place of `this run goes alone`. In its first minute a new run behind a
  paused program prints nothing: it has not looked yet.
- **The timeout.** 3600 s (`--timeout`, or `DARK_ARMY_SUITE_LOCK_TIMEOUT`).
  Past it, or on `SIGTERM`, `SIGINT` or `SIGHUP` while waiting (one ignored at
  the start, as under `nohup`, stays ignored), the wrapper says
  `nothing ran - not a test failure` and exits **75**. `gate.sh run` reads exit
  75 with no failing ids as `LOCK TIMEOUT` (as `STILL WAITING` once the tool
  says so) and appends no ledger row: a wait is not an attempt. Claude Code
  moves a shell call to the background after 180 s whatever its timeout, so a
  run that may queue starts there and the agent ends its turn
  (`docs/session-state-contract.md`, *A helper never waits in a shell call*). *A caller with a time limit of
  its own passes `--timeout` below it, and treats 75 and 76 alike: nothing was
  tested.*
- **A slow line is never a failure** (26 Dec 2026). The one rule, for builders,
  reviewers and the merge check: a wait that ran out, or was cut off, costs time
  and nothing else. Two numbers hold it.
  **15 minutes** (`KEEP_PLACE`): the same run started again within them takes
  its old place. Its row carries `key` (16 hex of the folder and the run: a
  whole suite by its card folder, anything else by its exact words and folder,
  never the command itself) and `joined` (the nanoseconds in its ticket's
  name); the newest row with that key decides, only `gave_up` and `left` give a
  place back, and one already taken back is not given twice. The returning
  ticket carries the old time in its name, so every copy since 23 Dec lets it in
  first by name alone. While it is away it has no ticket and nobody waits for
  it. It says `suite lock: back in its place in the line, first joined
  HH:MM:SS` and its row says `"kept": true`; `wait_s` and `acquired ... after`
  stay that one wait. Front and short runs keep no place: they stand at the
  front by their own rule.
  **Three hours** since it first joined (`WAIT_MOST`): under them the closing
  line says to start the same command again, its place kept; from there it says
  `STILL WAITING`, that nothing is wrong with the change, and to start it again
  later. It never says stop. A front run prints neither line. Exit 75 in both.
  A build reports `partial`, the card left open; a reviewer answers
  `VERDICT: WAIT` (`docs/card-worktrees.md`, *Review & merge*). A red test, a
  run the line ended (76) and a test that cannot start are judged as before.
  The figures behind it, from `suite-runs.jsonl` on 26 Dec 2026:

  | | Last 24 h | Whole record (from 23 Dec) |
  |---|---|---|
  | Rows | 310 | 1,215 |
  | Gave up | 9, all after 60 min | 31 (18 of them the old 15 min limit) |
  | Cut off by a signal (`left`) | 10, four of them after 10 to 12 min | 40 |
  | Median wait of runs that ran | 26.1 min | 11.0 min |

  33 of the 44 retries on record that came within two hours came within 15
  minutes. No merge check had ever given up: 63 `--front` rows, median wait
  3.8 min, most 9.4.
- **A command that cannot start never joins the line** (24 Dec 2026).
  `tools/phone_run_check.py` reads a command that names `xcodebuild` as its
  shell expands it, without running it (a function named `xcodebuild` prints
  the words, with an empty `PATH`), and only when it is one bare `xcodebuild`,
  alone or after one `cd`, naming a `-project` that is on disk. In order: each
  simulator named is on this Mac, each `-only-testing:` / `-skip-testing:`
  target, class and method is there, and `xcodebuild … -showBuildSettings`
  (without the destination and result paths, 20 s) does not answer with an
  unknown build action, an invalid option, a missing value or a missing
  scheme. A refusal says `not queued: <why>; nothing ran`, records `refused`
  and exits **77**; `gate.sh run` prints `NOT QUEUED` and it is no attempt.
  Anything it cannot read for certain, a timeout or a failed check goes ahead,
  and the merge check's `--front` runs are never read. About 2 s for a command
  that can start. A card's run allowance shares the code **77** and the
  `refused` end word, and the first words tell them apart: `suite lock: not
  queued:` here, `CARD RUNS USED` or `STUCK TWICE ON THIS CARD` there (*A card's
  run allowance*).
- **App builds take a short lane** (24 Dec 2026). A build with no test action
  goes next after the current run, still one phone run at a time, and behind the merge
  check's front runs: `docs/card-worktrees.md`, *The merge's place in the
  queue*, has the order. Nobody asks for the lane; it is read from the command.
  A card folder whose last app build held more than 300 s waits in the
  ordinary line until one is quicker. It is never ended early for that: its
  limits are the ordinary ones.
- **A stuck or runaway run is ended** (22 Dec 2026). Every 10 s the holder looks
  at its own programs: everything below the command by parent, plus any seen
  there before and since left to `launchd`, known by pid and start time.
  Between looks it notes them twice a second from the kernel, not `ps`: on a
  loaded Mac one `ps` takes seconds, and a program whose parent came and went
  meanwhile was left running after a stuck run was ended (27 Dec 2026).

  **The app on the iPhone counts too** (24 Dec 2026). Phone tests run in an app
  the simulator starts, nobody's child here, so a healthy run read as stuck:
  one `xcodebuild` gained 0.25 s while `BobPhone` gained 11.3 s, and that run
  ended green with `quiet_s` 210.6 (another had 230.8). While one of the run's
  own programs is an `xcodebuild` running `test` or `test-without-building`,
  what the apps on *its* phone gain is added to the run's work. The phone is
  read from that program's arguments (`id=` or `name=`) and from the phone's
  `device.plist`; an app is left out only when it is known to be on another
  phone, so arguments or a `device.plist` that cannot be read count every app.
  The copies Xcode makes to test on several phones at once
  (`XCTestDevices/`, *Clone 2 of iPhone Air*) count as the phone they copy.
  An app is only counted, never signalled or measured, and a widget is not one.
  A frozen run still ends 300 s after its last work; a hung test whose app
  keeps drawing ends by *Too long*.

  | Limit | Ends the run when | Flag (0 is off) |
  |---|---|---|
  | Stuck | under 1.0 s of processor time in 300 s, all its programs and, while it tests, that phone's app together | `--idle-limit` |
  | Too long | 1200 s since its turn began, 1800 when the command says `pytest` and for `phone_look_pictures.py`, 3000 for `phone_archive_check.py` (its own limit is 45 min) | `--run-limit` |
  | Memory | one program holds over 12 GB of physical footprint on two looks | `--memory-limit` |

  **Slowed time does not count.** While the record of a live helper lists the
  wrapper itself (*A quiet Mac while a merge is tested*), the *Too long* clock
  stands still and the idle window starts again at every look; the memory limit
  stays. The row then says `slowed_s`. The hold's own limit bounds it.

  Only those programs are signalled (`SIGTERM`, then `SIGKILL` after 15 s), each
  only while its start time still matches; never by name or group, so
  simulators, the pty broker and other cards' runs are not touched. The wrapper
  says `ended a stuck run (...) - not a test failure` and exits **76**: not a
  pass and not a failure, start it again once. `gate.sh run` appends no row,
  keeps the log as `...stuck<j>.log`, and two for one gate in one dispatch end
  the dispatch (exit 3). A stuck `xcodebuild test` is first tried once more,
  under the same turn, on another iPhone that is already `Booted` in the same
  runtime (none, or an `id=` destination: no repeat). If `ps` is refused only
  the time limit holds, and ends the direct child alone.

  *Why processor time and not silence:* output is often hidden behind `tail`.
  Measured 22 Dec, by the run's own programs: frozen phone runs used 6.7 s in
  40 min, 5.9 s in 963 s and 5.2 s in 947 s (at most about 0.9 s per 5 min); a
  good traced run used 0.5 to 1.6 s a minute. A good phone run is 2.3 to 4.6 min. The memory limit comes
  from one Swift test that grew past 58 GB.
- **The record.** `suite-runs.jsonl` beside the lock (0600): one line a run or a
  waiter that left, with `at`, `label`, `cwd`, `wait_s`, `held_s`, `device`,
  `ended` (`own`, `stuck`, `over_time`, `memory`, `gave_up`, `left`,
  `refused`), `tries`, `code`, `quiet_s` and `peak_gb`; never the command.
  A front run's row also says `calm_s` (seconds the other cards were slowed, 0
  when none were) and `calm_most` (most programs at once), neither with the quiet
  switched off, and a run slowed for
  somebody's merge says `slowed_s`.
  Also `kind` when known, `place` (2 only) and `room_s` (seconds only the guard
  held it), and `key`, `joined` and `kept` on an ordinary run that joined the
  line. A run that passed a held turn lock says `"no_turn": true`; a missing key
  is no. It is appended and trimmed under `<lock>.turn` (waited for 2 s, then
  appended without it and not trimmed). A
  recognised whole suite's row also says `"suite"` (`host`, `panel` or `phone`)
  and a phone test's `"phone": true`; a row without `phone` counts as a phone
  test when `device` is set. A look picture run's says `"pictures": true`. An
  app build's row also says `"build": "lane"` or `"line"`, and the holder line
  of one in the lane says `"short": true`. Kept to 2,000 lines past
  3,000. A merge check's rows also carry `"front": true`, read by the report's
  `--merges` view (`docs/card-worktrees.md`, *The merge's place in the
  queue*). `python3 tools/suite_line_report.py --since <ISO> --builds 10` reads it
  with the board and answers `test line: MET | NOT MET | TOO FEW` (median wait
  at most 30 min, median build at most 80, no ended or retried hold over 21),
  after saying how many waits ran out and how many runs came back to their
  place.
  `--pairs [--since <ISO>]` compares whole suites run together (at least half
  their time beside another row) with runs alone (from the whole record, 30 s
  of the record's own skew allowed):
  medians, red and ended runs, guard seconds and the slowing
  `O / (A - H + O)` (O overlapped, H held, A the alone median), and ends
  `two at once: SAFE`, `NOT SAFE` (a median slowing over 1.5, or a run together
  ended by the line) or `TOO FEW` (under 2 together or 3 alone of any kind).
- **A dead holder.** The kernel drops a `flock` when its process dies, so a
  killed run never strands the queue; the next waiting run starts at once.
  `SIGKILL` on the wrapper alone leaves its pytest running unlocked, which is
  accepted: letting the child inherit the descriptor would let a lingering
  build-service process hold the lock forever. Other signals are forwarded and
  waited on.
- **Re-entry.** The child runs with `DARK_ARMY_SUITE_LOCK_HELD=<wrapper pid>`.
  A wrapper that starts with that variable naming a live pid runs its command
  directly and unwatched (the outer wrapper watches it), because a suite whose
  tests call `gate.sh run pytest-full` must not wait on itself. A dead pid is
  ignored.
- **What is locked.** Whole-suite runs and the panel's build-and-test, and
  `gate.sh run` wraps its `pytest-full`, `swift` and `phone` gates itself unless the argv
  already names `suite_lock.py` (the gate finds the tool from its own folder, however it was called, and warns when it is missing); the phone's simulator tests are locked too, whoever runs them. Not locked: a single test file, `gate.sh`'s
  touched and guard runs (watched only, *Small runs do not queue*), its
  baseline replay and `classify` (by id), and CI. A lock that cannot be opened
  at all (a sandbox that refuses `~/.dark-army`) runs the command unlocked with
  a line saying so; the lock is never the reason a run cannot happen.
- **The landing's whole run.** In Dark Army's own checkout the merge check
  (`tools/landing_check.py`, `docs/card-worktrees.md`, *The checks*) runs the
  whole host suite on every merge commit (the test tools' own tests only when
  something they read changed), at the front of the queue, with its
  waiting and its testing timed apart (`docs/card-worktrees.md`, *The checks*,
  has both budgets and what each ending records). A side-by-side review
  therefore runs only what its change touches.
- **Deploys.** A deploy's host and panel suites take this queue too, through
  `tools/deploy_suites.py` and `gate.sh run`, on eight workers; its reused host
  run takes only the unlocked guard set (`docs/deploy.md`, *The suites, in one
  command*). Its phone release build takes the queue under `phone-archive`.
- **Low priority.** `child_argv()` in the tool is the one place the command line
  is shaped; a change that runs suites under `nice` adds it there and nowhere
  else. The merge check's suites run at normal priority
  (`landing_check.queued`): they are what everything else steps back for.
- **Reviews.** A Review & merge helper runs small covering files while it
  fixes, then each whole suite once on its last commit, through this queue
  (`dispatch.REVIEW_TEST_ORDERS`, `docs/card-worktrees.md`, *Review & merge*).
  Exit 75 there is judged by *A slow line is never a failure*. The orders reach a
  review once the app is rebuilt and restarted; one already running keeps the
  orders it opened with.
- **Small runs do not queue.** A card's `pytest-touched` run (the touched files
  and the guard checks they can affect, `docs/ship-efficiency.md`, *One full run per card*) takes
  four workers and no suite lock: targeted runs were never queued, waiting cost
  more than the overlap, and `host/tests/worker_share.py` already caps the
  workers of all runs together. A pick answers `full` only when the picker
  itself failed; that is an ordinary `pytest-full` and queues.
  **The stuck rule still watches it**, and the guard run too: `gate.sh run`
  starts both through `suite_lock.py --watch-only` (pytest commands only), which
  takes no place or ticket, asks no allowance and writes no row. A run with no
  processor work for five minutes is ended with exit 76, neither a pass nor a
  failure, and is not an attempt. The 30-minute and memory limits do not apply,
  so a slow run that still works is left alone (31 Dec 2026: a frozen touched
  run held its place for over an hour).

**What one run does to the Mac**, sampled every 10 s on 26 Dec 2026, other
agents working:

| Run alone | Load (1 min) | Memory pressure | Free memory |
|---|---|---|---|
| whole panel run | 4.1 to 5.2 | 1 | 60% or more |
| phone test, app already built | 4.4 to 6.0 | 1 | 62 to 65% |
| look pictures (a build from nothing) | up to 48 | 2 for about 220 s | 63 down to 36% |

So a picture run goes alone. **Two at once, measured** the same day on this
Mac (8 runs, every one green first try; `two at once: SAFE`):

| Kind | Alone, median | Beside another kind, median | Slowing while overlapped |
|---|---|---|---|
| host | 379 s (86 runs) | 300 s (3) | 0.79 |
| panel | 275 s (59) | 310 s (3) | 1.13 |
| phone | 753 s (40) | 799 s (2) | 1.09 |

While two went, load stayed at about 17 or under of 18 cores, memory pressure
normal, at least 53% of memory free and swap unchanged. The limit is 1.5.
These panel runs were still one process. The split suite (*The panel suite is
eight processes*, above) is shorter and busier and has not been measured beside
another kind; `--pairs` also takes its alone median from the whole record, old
panel runs included, so its panel figure flatters until those rows are gone.
The raw readings stay on this Mac, in the
uncommitted `manual-check/2026-12-26-two-test-runs-at-once/`. Two whole host runs side by
side saved only 3% on 24 Dec, so two of one kind never pair.

## A quiet Mac while a merge is tested

While a finished card's merge is tested, the heavy commands of running cards, in
every project, step back to the Mac's background policy, and come back by
themselves. Nothing is stopped or failed. `tools/quiet_mac.py` holds the rule;
the merge check's run (`--front`) starts it when its turn begins and stops it
when the run ends. Only merges whose checks go through this test queue count,
which today are Dark Army's own.

**Who is slowed.** An assistant (`claude`, `codex` or `grok`) working in a card
folder (`/.worktrees/`): each shell it started and everything below it. A card
folder's program left to `launchd`, with everything below it, unless an
assistant is below. A program is slowed once two looks (5 s apart) have seen it,
so a hook or a short command never is. **Never slowed**: an assistant itself
(also one started inside a command), its message servers and `caffeinate`, the
terminal's own shell, the person's apps, a session in a main checkout, Dark
Army, the terminal host, the merge check and the merging card's own folder, and
a run of an older copy of this tool while it holds a place (it would count the
slowed time against itself). Simulator apps are started by `launchd` and are not
slowed; their `xcodebuild` is.

**Who keeps full speed: plays that already hold themselves back.** Model
Trains' check plays start fewer of themselves while a merge is tested, so
slowing them too made them pay twice (27 to 28 Dec 2026: 34 of 136 passed plays
in runs slowed at some point took 1.7 times their usual time or more, 0 of 51 in
runs never slowed). The list is closed and short (`SELF_LIMITED`): `node`
running, as its second word,
`…/model-trains/.worktrees/<folder>/scripts/play/run.mjs` or
`…/scripts/look/speed.mjs` or `…/same.mjs`. **Only a command that takes one of
the places it halves itself may be on it**, so any other `look` script is
slowed. Only the play's own tree is left alone (the play,
its browser, everything below); the shell and `pnpm` above it and the build or
unit test beside it are slowed. A play started below work already slowed is born
slow, so it is given full speed back at the next look (5 s, a little more on a
loaded Mac). Its helpers whose parent has gone are remembered for the rest of
the hold. `run.mjs start` (a hand-driven session, which takes no place) is
slowed, and so is a leftover browser of a play Dark Army never saw. Words that
cannot be read mean slowed. The words are read from the kernel at every look
(`KERN_PROCARGS2`), never kept per pid: a shell becomes the play under the same
pid and start time.

`pnpm play` writes `node scripts/play/run.mjs <words>` over its own name
(`process.title`, Model Trains' `scripts/elsewhere/ask.mjs`), so the program's
name and first word are that whole line and what follows is leftovers. Such a
line starting `node ` is split on spaces and judged by the same rules. The
script is relative there, so a card folder with a space changes nothing; a title
cut short, or naming a script by a path with a space, is slowed.

**Watching it.** Before this landed, the last ten merges read (30 Dec 2026,
`python3 tools/suite_line_report.py --merges 10 --since 2026-12-30T05:16:00`):
`with the quiet: 10 merges, testing 8.0 min median, 2 with a red run`. After
ten more merges, run it again with `--since` the landing time. Up to 3 min more
in the median is accepted; past that, go back.

**Going back.** Revert the merge of the card "Check plays keep full speed while
Dark Army tests a merge". The next merge check already runs the old rule, with
no rebuild. `quiet_merges: false` is **not** the way back: it stops slowing
everybody.

**The experiments** (27 Dec 2026, throwaway programs only, load 25 to 68).

| Question | Answer |
|---|---|
| Can a running program be put in the policy from outside, without root? | Yes: `setpriority(PRIO_DARWIN_PROCESS=4, pid, PRIO_DARWIN_BG=0x1000)`; priority 31 became 4 at once |
| Can it be undone? | Yes, `setpriority(4, pid, 0)`. Undoing twice, or a program never slowed, is harmless; one that chose the policy itself keeps it |
| Do children inherit it? | Yes, and they stay slowed after the parent is undone. Each needs its own undo |
| Can it be read back? | No: `getpriority` answers 0 for another program. So there is a record |
| Is `nice` reversible? | No: `renice 0` after `renice 10` is refused |
| How much slower? | Fixed work, 0.75 s became 1.4 s; a whole suite in the policy (row D below) 3.4 times |
| Side effect | A 10 ms sleep woke 200 to 300 ms late. Test limits under a second are at risk |

**The limits.** At most 2,700 s of slowing added up over one stretch, then 600 s
at full speed, also across merge checks; a gap of 600 s without slowing starts a
new stretch. Between two suites of one merge nothing is slowed. During the rest a
new run may start.

**It always ends.** The helper is its own small process at normal priority,
waiting on a pipe the tested command never holds: a byte when the run ends, end
of file when the run is force-killed. It then gives back every recorded program,
everything below it and every program in a card folder, looking again until it
finds nobody new (a child born meanwhile inherits). A program born under a slowed
one whose parent left before a look is in no record (a build server, a detached
test server), so it also gives back everything left to `launchd` that started
since this hold first slowed something; on a program never slowed that is
harmless. If the helper was killed too,
the next run of the tool undoes the record at its start.

**The record**, `<lock>.slowed` (0600, replaced whole): `pid` (the helper),
`at`, `owner` (the front run), `first` (when this hold first slowed something,
0 once undone), `since`, `slowed_s`, `ended`, `rest_until` (the
stretch), `calm_s` and `most` (this check), `cards` (8-character card ids) and
`slowed` (`[pid, start time]`). A pid is written before it is slowed. The helper
holds a `flock` on `<lock>.quiet` for its life; a second one waits for it. With
`$DARK_ARMY_SUITE_LOCK` set, only programs working below that file's folder are
ever touched, so a test reaches no real card.

**New runs wait.** An ordinary run asking for a place while a living front holder
is there and the hold is not resting waits, saying `a merge is being tested, so
this run starts after it`. Front runs and the ticket order are unchanged. The
work map (`docs/fleet-map-contract.md`, *The road*) says `Slowed down while
another card is tested for its merge` beside a slowed card.

**The switch.** `"quiet_merges": false` in `preferences.json` beside the lock
turns all of it off at the next look, with no build. Absent is on; there is no
Settings row. An older copy of the tool ignores `slowable`, `calm_s`,
`slowed_s` and the two files.

**Before, 27 Dec 2026**: the card's own count that day, 11 checks passed (median
14.6 min with the wait) and 6 failed, 143 min wasted, finished to merged median
4.8 h; through `suite_line_report.merges_of`, card folders only, 20 merges,
median testing 11.2 min, median wait 5.7 min, 7 with a red run; median and
longest per suite: host 538 / 1490 s, panel 153 / 352 s, phone 493 / 734 s.
Since 23 Dec: 105 merges, 7.2 min testing, 16 red. The record keeps about six
days. `suite_line_report.py --merges 10` prints testing time and red runs for
merges with and without the quiet.

**The signal other projects read.** A holder line (both places, `<lock>` and
`<lock>.2`) with `front` equal to `true` means a merge is being tested, only
while its `pid` lives. `front` is only ever `true` and only a merge check sets
it; `began` and `since` are epoch seconds; the line is never cleared; neither
key is renamed.

| Card | Does | Does not |
|---|---|---|
| this one (7f2b6435) | slows what running cards of any project have going, Model Trains' plays apart (*Who keeps full speed*); owns the signal's shape | count or limit plays; touch model-trains |
| model-trains 943b32d3 | how many plays run: six, three while the signal stands (`front === true`, a live pid, `began` or `since` at most 3600 s old) | slow anything; change Dark Army |

## Sharing the long files

`--dist loadfile` keeps one file on one worker, so the longest file set the
length of the whole run. A file listed in `HEAVY` (`host/tests/balance.py`)
goes in parts that different workers take at once, and the listed parts start
first, heaviest first; the rest follow in collection order. `host/conftest.py`
wires it in for `--dist loadfile` only; any other `--dist` is left alone.
Every row of one function stays in one part, and no test moves or is renamed.

**To add a file**: give it a line in `HEAVY` with its seconds of test time and
a number of parts (1 names it for the order only), check
`cd host && .venv/bin/python -m tests.balance plan --workers 8`, then run it
three times on 4 workers through the queue. Tests that break when they run side
by side go in one part by name in `PLACED`, or the file goes back to 1 part,
with the reason written beside it. A file nobody lists runs as before.

**A helper that dies** (a test past its 300 s ceiling ends the whole process)
is replaced, and `SharedLongFiles` hands on what it had left: the test that was
running is reported failed by name and not run again, and no helper is left
holding a single test, which it would wait on for ever (xdist 3.8.0 starts a
test only once it knows the next one). Helpers that die together are each
replaced; one still reading its tests is given work once it has read them, where
xdist would end the run with an internal error. `--max-worker-restart 0` was not used: a
helper dying before its first test then gives `no tests ran` with exit 0, and
after a later death the rest never runs while the summary names one failure,
which the merge check could run again alone and pass. A test going longer than
four minutes (`faulthandler_timeout`, `host/pytest.ini`) writes its stack into
the run's log and goes on.

Whole host suite on one Mac, 25 Dec 2026, eight workers asked, other work going
on; wall is pytest's own time, without the wait for the queue:

| Run | Wall s | User s | System s | Tests |
|---|---|---|---|---|
| before sharing | 462.67 | 1220.13 | 1080.84 | 26807 |
| after sharing | 343.55 | 992.85 | 939.33 | 26818 |

## A card's run allowance

*24 Dec 2026.* One card made 38 test runs. The queue now counts the runs of
each card: 20 in all and 8 phone test runs (`CARD_RUNS`, `CARD_PHONE_RUNS` in
`tools/suite_lock.py`), with a warning from the 12th (`CARD_RUNS_WARN`). On the
queue's record that day the median card made 5 runs and 80% made 14 or fewer;
of 59 cards 14 reached 12, 7 passed 20, 5 passed 8 phone test runs (four of
them also passed 20) and 8 met either limit, nearly all from two redesigns.

**What counts.** Every row of the card's folder (`.worktrees/card-<8 hex>`)
that ran, in every session and round: a red, stuck, over-time or one-second run
counts. Rows ending `left`, `gave_up` or `refused` and the merge check's
`front` rows do not. A run outside a card folder (the main checkout, CI, a
release) has no allowance. A phone run that ends 75 (the simulator stayed taken,
or was looping) does not count, including one a loop cut off part way; nor does
a look picture run that ends 75 (`gate.sh simulator-own`'s phone kept crashing
and nothing of ours did). An unreadable record lets the
run go ahead and prints `card runs: unknown`. A bad line in the grants file is
skipped on its own; an unreadable grants file means no runs were added. Because
the record is trimmed, a card's oldest runs are forgotten after about six
days.

**What it says.** Each run of a card prints
`card runs: 13 of 20, phone tests 5 of 8`. At the limit an ordinary run is
refused with `CARD RUNS USED` and exit **77**: nothing runs and one row ends
`refused`. For this refusal and the stuck-twice one, `gate.sh run` writes no
ledger row, repeats the tool's first line and exits **3**, which stops the
dispatch; a command that was only `not queued` stays `NOT QUEUED`, exit 77.
Past the phone limit alone only phone tests are refused.

**The closing run is never refused for the count.** The tool knows it by the
command: the exact whole-suite command for the host, the panel or the phone,
wrapped or not. One extra word (`-k`, `-only-testing`), an app build or a
picture run never matches. Whole suites count like any run, and past the limit
each may be red twice; a third needs the Lead, and a green one ends it. Only a
test failure is a red: exit 75, 76, 126, 127 or a signal is not.

**Adding runs.** In the card's folder:
`python3 tools/suite_lock.py --grant 5 --by lead --reason "<why>"` (`--by` is
`lead` or `person`, 1 to 5 runs, a reason is required). It appends to
`suite-grants.jsonl` beside the lock (0600), raises both limits by that number
and clears the stuck and twice-red counts.

**Stuck twice.** Two rows of one kind (phone test, or everything else) ending
`stuck` since the last grant refuse further runs of that kind, whole suites
included: `STUCK TWICE ON THIS CARD`, exit 77. That is a fault in the tools, not
in the card. Over-time and memory ends do not count here.

**The report.** `python3 tools/suite_line_report.py --cards [--since <ISO>]`
prints per card the runs, phone tests, stuck, refused and added runs (who and
why), and ends `card runs: MET` or `NOT MET`.

It is a guard against waste, not a boundary: an agent that wants to get round
it can. It is also not the suite time budget: the allowance limits how often one
card uses the queue, the other how many tests there are and how long a run
takes.

## Dark Army's own share

*Measured 1 December 2026, 02:05-02:18, with `tools/daemon_churn_probe.py
--threads`; the follow-up to `plans/2026-11-30-trim-dark-army-cpu-busy-fleet.md`.*

**Standard conditions** (the same for the `after` row): at least five live
sessions (`sessions live` in the probe's line), a 120 s window, no test suite
or build running on the Mac (`machine_load_probe.py snapshot` at the start read
`load: 2.66 2.21 2.02 on 8 cores`), the panel shown on its Inbox tab with no
terminal pane. **What the before reading could not meet:** the panel process
was not running at all (the app had been relaunched two hours earlier and the
panel had not been opened), and opening it is a person's gesture, so the
`before` row has no panel figure and the panel's own share is unmeasured here;
the 30 Nov pre-reading in the plan (panel 25 / 24%, taken while a suite ran and
a terminal pane showed) stands only as a hint. The per-thread readings below are
therefore the daemon process's, with no SSE client attached.

| reading | total % | daemon process % | panel % | winner thread s | sessions live |
|---|---|---|---|---|---|
| before | 19.6 | 19.6 | not running | 7.3 | 10 |
| after | 5.8 | 5.5 | not running | 0.8 | 9 |

Per-thread seconds over the 120 s window, daemon process (`ps -M`, threads
named by position; positions follow thread creation, which matches
`sample`'s thread order, so `t2` is the asyncio loop and `main` is AppKit):

```
  t2    7.3s     the asyncio loop thread
  main  3.0s     the AppKit thread (strip, timers)
  t4    2.5s     executor worker (the one doing the board's SQLite work)
  t3    1.7s     executor worker
  t15   1.5s     executor worker
  (16 more threads, 1.3s down to 0.0s)
```

The pty broker over the same window: 0.4% (0.6 s on `main`, the rest 0.0 s).
The hook handler (`ps` sampled ten times over a minute for short-lived
`python3` interpreters): none seen, so it is nowhere near a tenth of Dark Army's
own total and no follow-up is filed from this reading.

- **Winner:** Dark Army daemon process / asyncio loop thread (`t2`) / the SSE frame build in `ApiServer._flush` (branch D1)

Why that one. The loop thread used the most seconds (7.3 of 23.9 for the whole
process; the AppKit thread, where the strip animates, used 3.0). A native
`sample` of the loop shows it in `kevent` for 99% of its samples with no
`_json` frames in this window (nobody was reading the stream, and `_flush`
returns at `if not self._clients`), so on the loop the work with a figure to
trim is what a connected panel adds. The differential that `curl -N
/api/events` gives (a full read-only client, standing in for a panel
because the real one could not be opened) shows it: over 60 s with the
client attached the loop thread went from 0.5 s to 1.4 s and the process from
6.7% to 7.5% (a quieter minute than the 120 s reading), at one 794 KB frame
every two seconds, 88% of it the board's 324 cards. Timed alone on that
state, building one frame costs 11.6 ms for the board (a `_news` walk and two
`json.dumps` of 700 KB) before the agents section, and a busy fleet's frames
come at the 0.2 s floor, so the build alone is a tenth of a core there. This
is the one mechanism on the loop thread that scales with the fleet being busy,
it is periodic (per flush) rather than event-driven, and the daemon replaces
the board section whole rather than mutating it, so the trim is exact.

The trim applied (D1): `_Frame` keeps the board's clock-stripped form and both
serialisations from one flush to the next, keyed on the object's identity, and
rebuilds them only when the daemon hands over a new board. The same 794 KB
state builds a frame in 1.0 ms (board part) instead of 11.6 ms, with
byte-identical output. Pinned by `host/tests/test_cpu_trim.py`. Not measured
and not trimmed: the panel (its decode of the frames and its row and clock
redraws, the 30 Nov hint's largest figure) and the executor workers
(`t4`, `t3`, `t15`); the runner-up card should start there, with the panel
reading taken under the standard conditions.

### The second reading, with the panel

*Measured 4 December 2026, about 21:23-21:26, with the first trim (D1) installed (the
installed `api_server.py` carries `_held_sections`; `git merge-base
--is-ancestor 046dcf01 HEAD` exits 0); `plans/2026-12-01-trim-runner-up-cpu-sampler.md`.*
Conditions: nine live sessions, a 120 s window shared by the daemon and the pty
broker probes (run together), `machine_load_probe.py snapshot` at the start read
`load: 2.29 2.41 2.98 on 8 cores`, no suite or build running. **The panel was
not running again** (`pgrep -f 'MacOS/Dark Army --hidden'` empty; opening it is
a person's gesture and a run never opens, restarts or installs anything), so
this reading is daemon and pty broker only and the panel's own share is still
unmeasured: it is the one gap left in the picture. The `after` row above is the
D1 reading: the loop thread fell from 7.3 s to 0.8 s and the daemon process from
19.6% to 5.5%.

Per-thread seconds over the 120 s window, daemon process (pid 1918; `ps -M`,
threads named by position; `main` is AppKit, `t2` the asyncio loop):

```
  main  3.0s     the AppKit thread (strip, timers)
  t2    0.8s     the asyncio loop thread
  t4    0.4s     executor worker
  t3    0.3s     executor worker
  t6    0.3s     executor worker
  (15 more threads, 0.2s down to 0.0s: 1.9s together)
```

The pty broker (pid 1140) over the same window: 0.3% (0.5 s on `main`, the rest
0.0 s). Panel: not running. `total s` is the sum of every thread line of the
two probes: 6.7 + 0.5 = 7.2 s.

`sample 1918 10 -mayDie` of the AppKit thread: 8623 samples, 8428 of them idle
in `mach_msg` (the run loop waiting), 191 busy. Of those, 106 are the strip's
`rumps.Timer` firing `_animate_icon` (31 in `-[NSStatusBarButtonCell
setAttributedTitle:]`, of which 18 are AppKit measuring the title; the rest
Python building the title's attachments and attributed strings) and 85 are
Core Animation drawing the status button (`-[NSControl drawRect:]` 57). Family
counts over the thread's frames: `CoreText` 85, `objc_msgSend` 21,
`NSStatusBarButton` 6, `NSImage` 9, `NSAttributedString` 2, `_json` 0,
`sqlite3_step` 0, `pread` 0. The strip's families lead, so the mechanism is the
strip tick (branch M1). Nothing ranks above it, so no skipped pairs and no
follow-up is filed from this reading. The AppKit-owned part (measuring and
drawing the title the button is given) is not what M1 removes; the Python
allocation and assembly of the title on every frame change is.

- **Runner-up:** Dark Army daemon process / AppKit main thread (`main`) / the strip tick's title assembly in `_render_strip` (branch M1)
- **Runner-up share:** 3.0 of 7.2 = 41.7% (threshold 10%): trim

The second trim applied (M1): `_render_strip` factors its run building and its
assembly loop into `_strip_runs` and `_assemble_strip` (moved whole, the
spacer rule untouched) and keeps the assembled title per full `sig` in a bounded
dict (`STRIP_TITLE_CACHE_MAX` = 64, cleared past it), so a working strip, whose
frame name changes every `ICON_TICK`, builds each distinct title once per frame
cycle and later ticks hand the button the cached object. Every `sig` miss still
runs `setAttributedTitle_` and `_speak_strip`; the `sig` repaint skip, the
measure path and every cadence constant are unchanged. Pinned by
`host/tests/test_cpu_trim.py` (builds counted over a cycling strip, one more on
a changed count, the cached title equal to a fresh instance's, the bound).

- **After the second trim:** (fill in after installing - see the manual check in the plan)

**The enrich pass's helper reading (6 December 2026).** One corner of the
executor workers, timed alone with `host/.venv` over the fifteen Claude
transcripts written in the last hour (24.2 MB, thirteen async children
pending): on a warm pass with nothing new, `StatsCache.get` cost 0.7 ms for
all fifteen, but `BackgroundSpawns.running` cost 3.8 to 15.4 ms, because it
re-read up to `TAIL_BYTES` (256 KiB) of every pending child's transcript on
every enrich pass (about 3.3 MB per pass, up to four passes a second on a busy
fleet), whether the child had moved or not. The trim:
`host/dark_army_daemon/subagent_watch.py` keeps each pending child's last
reading keyed on its identity, size and mtime (`_tail_unless_same`), still
opening non-blocking and testing the descriptor on every look, and reads the
child again only when that key changed; the park rung (`running_ids`) still
reads fresh at every Stop. Pinned by `host/tests/test_background_helper_rows.py`
(an unchanged child is read zero times, a moved one at once, a FIFO refused on
every pass). The terminal-title signal that prompted the measurement was set
aside: Dark Army takes the title pen from all three harnesses
(`docs/context-host.md`, *`terminal_title.py`*), so the only title in a hosted
terminal is its own badge, never a harness's busy spinner.

## Agent suites at low priority

*Measured 8 December 2026 on an Apple M5 Max, 18 cores (`hw.perflevel0` 6,
`hw.perflevel1` 12); the follow-up to
`plans/2026-12-07-run-suites-at-low-priority.md`.*

Every suite and build an agent starts runs through
`.claude/skills/buildidea/low-priority.sh` (`gate.sh run` and the baseline
replay do it themselves; the verifier's suite rows name it). CI does not.
`SHIP_PRIORITY=normal` is the person's switch for a run they are waiting on.
The merge check is the exception: it runs at normal priority, and while it goes
the running cards step back instead (*A quiet Mac while a merge is tested*).

The full host suite, `cd host && <prefix> .venv/bin/pytest -q -n 8 -p
no:cacheprovider`, was run once per candidate with `/usr/bin/time -p`, while a
normal-priority probe (2,000-odd `time.sleep(0.005)` calls for as long as the
suite ran) recorded how late each wake-up came. Another agent's work shared the
Mac, so the 1-minute load was 5.2 at the start (above the plan's 4; it could
not be brought lower) and 8 to 12 during the runs.

| Candidate | Prefix | Wall s | User s | Sys s | p50 ms | p99 ms | Green | Chosen |
|---|---|---|---|---|---|---|---|---|
| A | none | 67.3 | 217.3 | 167.1 | 1.26 | 1.29 | yes | no |
| B | `nice -n 10` | 68.3 | 231.6 | 175.7 | 1.26 | 1.62 | yes | yes |
| C | `nice -n 10 taskpolicy -c utility` | 151.7 | 402.4 | 287.6 | 1.26 | 2.52 | yes | no |
| D | `nice -n 10 taskpolicy -b` | 229.5 | 519.8 | 338.4 | 1.29 | 2.57 | yes | no |

**Rule.** Eligible means green and wall time within 1.3 times A's (87.5 s).
Choose the eligible candidate with the lowest p99; if a milder one (B, then C,
then D) is within 20 % of that p99, take the milder; if none is eligible, B.
C and D are slower than the limit; B is the only eligible candidate and is
chosen. Every candidate keeps `nice -n 10`.

**What it shows, plainly.** On 18 cores the sleep probe is not squeezed by the
suite at all: p50 is 1.26 ms in every row and p99 stays within about 1.5 ms of
it. A repeat of A and B gave p99 1.28 and 1.30 ms, so B's 1.62 ms above is
noise, not a cost; the probe cannot separate B from A on this Mac. The choice
therefore rests on the rule and on `nice` being inherited by every worker and
child for free, not on a measured gain in this probe. Whether typing feels
better is the manual check on the card. `taskpolicy` cost two to three times
the wall time for no better p99, so it stays out. Processes launchd starts on
the command's behalf (the iOS simulator) do not inherit the priority.

**24 Dec 2026: never deeper than 10.** A wrapped command inside another one
added a second `nice -n 10` and reached 20 on macOS, where eight workers starve
and `os.nice(0)` raises `PermissionError`. `low-priority.sh` now lowers a
command only as far as niceness 10 and leaves one already there alone.

## Six steps, in order of measured CPU

Each step is: why, the step, the check. Take `before.json` first, do one step,
take `after.json` after a minute, and `compare`.

1. **`~/.rabbit-agent` (about 99% CPU, a whole core).**
   *Why:* a background agent that is not Dark Army, not your editor and not the
   system, spinning for 19 days. *The step:* identify it with
   `ps -o command= -p <pid>` and `launchctl list | grep -i rabbit`, then quit it
   or disable its login item. *The check:* the `Other agent` family leaves the
   top twelve and its `family` line reads under 5%.
2. **The storage scan (about 86-108% CPU).**
   *Why:* opening System Settings ▸ General ▸ Storage starts
   `StorageManagementService` and `ApplicationsStorageExtension` and leaves them
   running for as long as the pane is open. *The step:* close System Settings.
   *The check:* the `Storage scan` family reads 0 processes.
3. **Memory and swap (4.3 of 5 GB).**
   *Why:* Chrome at about 3.1 GB and six assistants at about 1.8 GB leave the
   Mac paging, which is what makes typing lag. *The step:* close finished
   sessions (press Close on the row), keep `board_parallel` at 1, trim Chrome
   tabs. Settings ▸ Board ▸ *Load ceiling* (default 50%) holds further card
   starts while Dark Army's agents use more than that share of the Mac
   (`docs/context-board.md`). Full test suites also queue, two at most (`tools/suite_lock.py`). *The check:* `swap:` used falls and `pageouts` stops rising between two
   `watch` readings.
4. **Spotlight (128% CPU on the first reading).**
   *Why:* `mds_stores` indexes `node_modules`, `.build`, `.venv` and every
   card worktree under `.worktrees`, and re-indexes when they churn. *The step:*
   check `mdutil -s /`, add `.worktrees`, `node_modules`, `.build`, `.venv` and
   `~/.dark-army` to System Settings ▸ Spotlight ▸ Search Privacy, or let the
   re-index finish. *The check:* the `Spotlight` family stays under 10% over a
   60-second `watch`. *Without the Settings pane* (measured 7 Dec 2026 on
   macOS 26): a `.metadata_never_index` file inside a folder is **ignored** —
   the probe's marked folder was indexed within seconds — but a folder whose
   name ends `.noindex` is skipped. So the main checkout's `panel/.build` (2.2
   GB, rewritten by every Swift build) is a link to `panel/.build.noindex`:
   `mv panel/.build panel/.build.noindex && ln -s .build.noindex panel/.build`
   with no build running. `host/dist` and `host/build` are left alone:
   `build.sh` deletes and recreates them on every run, and unregisters
   `dist/Dark Army.app` from LaunchServices by that exact path.
5. **Dark Army itself (9-10% CPU, about 240 MB).**
   *Why:* it is the daemon, the menu bar and the panel together; the figure is
   known and measured by `tools/daemon_churn_probe.py --threads` (the reading
   is under *Dark Army's own share* above). *The step:* none here;
   a sustained figure above 10% is its own card. *The check:* the `Dark Army`
   family over a 60-second `watch`. Three repeated lookups the CPU ledger
   caught (7 Dec 2026) are now held: a transcript's first prompt (until the
   file changes), a folder's enrolled project (30 s, or until the enrolment
   ledger changes) and, for one board snapshot only, each project folder's
   resolved path (`dispatch.normalise_memo` around `_build_board_state`) —
   outside a snapshot `normalise_root` resolves afresh, as every other
   caller expects. The same snapshot memo holds the shared-session set (one
   `BoardStore.shared_session_ids` per snapshot, not a `by_session` per
   card) and a live session's folder (`dispatch.cached_realpath`);
   `done_awaiting_review` is held until the board file's change stamp
   (`total_changes`, `PRAGMA data_version`) moves; and the decision
   history's prune skips its whole-table cap sort while a table is under
   its cap, with date indexes for the 90-day cut. A second round: the
   run-health counts share that change stamp; a transcript's question
   result is skipped while the decision history is unwritten since it was
   checked; a card folder's label is held across board passes (a minute,
   or until the enrolled projects change); a bound card's outcome run row,
   once confirmed, is not read again (run rows are never deleted or moved).
   The deploy group's timed refresh asks `git status` at most once a minute
   per project while `.git` is unmoved (`deploys.STATUS_RECHECK_SECONDS`),
   which halved Dark Army's git commands; merge, release and worktree
   verbs read git afresh, never from these. Every spawn in the ledger now
   names its caller (`cpu_watch.run_as` across the executor hop).
6. **The editor (last, on purpose).**
   *Why:* about 3.6% CPU and 1.35 GB is real but small, and a main process that
   has been up 62 days is worth restarting. *The step:* quit and reopen VS Code,
   or choose the Terminal launcher in Settings so the editor is optional
   (`docs/terminal-launchers.md`). *The check:* the `VS Code` family's memory
   falls after a restart.

A repeated merge check of one branch runs only what changed since its last
whole run (`docs/card-worktrees.md`, *What passed is not run whole again*).

## The sealed fault check

`tools/fault_check.py` answers one question before a test is removed: which
tests notice a small planted mistake? It copies the tree (or a commit) into a
sealed box, runs the untouched tests there, records which lines each test runs,
plants faults one at a time and runs the tests that reach each one. Python
only: shell, the hook script, programs a test starts and Swift are not measured.

**The seal** is `tools/fault_box.py`. In a box a program writes only inside it,
signals only its own run, talks only over loopback (never ports 19874 to
19877) and to sockets inside the box, reaches no internet and no Apple events,
reads nothing private and starts none of `launchctl`, `osascript`, `open`,
`security`, `pkill`, `killall` or `shutdown`. It opens no terminal but its own,
to read or to write, and cannot reach the clipboard, the keychain, the phone
simulators' service or the services that start applications and post
notifications. `python3 tools/fault_box.py
prove` tries each of these against stand-ins of its own, one `refused` or
`allowed` line each. Every portion proves it first; no option goes on without it,
and a Mac whose listening ports cannot be listed runs nothing.

**What the seal does not stop.** A program in a box can reach any service on
this Mac's own addresses that listens on port 49152 or higher (those ports are
left to the tests' own servers), and any listener below it that `lsof` cannot
show to this user, such as another user's or a system one. It can read files
the profile does not name as private, other sessions' temporary files among
them.

The installed Python environment and `relay-ws/node_modules` are linked into a
box's tree from the checkout, to be read and never written.

**Two openings, approved by the person on 26 Dec 2026**, so that four protected
tests can run sealed. Nothing else is open:

- That the real `~/.dark-army/preferences.json` exists may be seen (its
  `stat`). It is never read, changed or linked, and nothing else there is seen.
- A new folder named `close-out-test-<32 hex>` may be made, used and removed in
  `/private/tmp/claude-<uid>`, where the first 16 hex are the box's own random
  tag (`DARK_ARMY_FAULT_BOX_TAG`). `test_ship_close_out.py` used it and now
  keeps its folders under pytest's own `tmp_path`, so it no longer needs it. A file
  or link of that name may not; nothing else there changes. A folder another
  program makes there, before or during a run, has no such tag and is refused,
  and a test folder already there when the seal is built is refused by name.
  The match ignores case. The tag keeps runs apart; it is no secret from a
  program that sets out to read it from this box's processes. Closing a box
  removes the real folders there that carry its tag, which a stopped test left.

| Command | What it does |
|---|---|
| `trial --count 40 --seed 7` | records the tree as it stands, plants 40 faults and names a test for each one caught |
| `clean --protected` | the protected files inside the seal, nothing planted; a failing one, or one that skips only in the box, fails it |
| `clean`, `record` (`--commit <sha>`) | the whole suite inside the seal, plain or with the line record |
| `baseline [--rebuild]` | both, for one commit on main, and a `baseline.json` naming it |
| `plan --sample guide\|blind --card NN --count N --seed S --kinds code,data` | draws faults on the baseline commit |
| `run`, `judge --card NN`, `confirm --card NN`, `report --check --card NN` | runs them; says what a removal loses; tries them on the finished suite; checks the result |

**The faults.** A reversed comparison, `and` for `or`, a dropped `not`, a turned
condition, a changed number or true/false, a dropped call, `return None`; for
data, a pattern with an alternative or anchor dropped or a quantifier or class
changed, and a table with one entry dropped. A constant set at import is run
against the tests that run or make a line naming it. A fault whose tests cost
over 60 s runs against the cheapest 60 s of them, and a test that did not run
is never said to have noticed anything.

**What does not count.** A test that fails inside the seal with nothing planted
is printed as excused and is never a witness; every test that caught something
is run once more unfaulted and struck if it fails, in `run` and in `confirm`;
`judge` refuses a sample where one has not had that run. A protected test that
skips is named; if it does not also skip outside the box for the same reason it
is excused, and the command fails. A protected test is never
excused: the run stops (`guard_tier.protected_entries()`, the tests that may
never be removed; `PROTECTED_CODE`, the parts where no missed mistake is
accepted). A judged removal loses a fault when a test that catches it is on the
list and none that catches it is still there unchanged: the same body, no new
table row, and its own row still in the table. Where the row cannot be told
from the test's name, every row must be there, and a table built by code counts
as changed. A BLIND sample is judged once: other lists need a new one, which
`plan --sample blind` draws from unused points after setting the judged one
aside (the result counts these as `blind_redraws`). `confirm` asks only for
test names pytest lists now, names each fault whose tests are all gone, and a
fault it could not run is an error.

**How long it holds the queue.** Every run goes through `suite_lock.py --label
fault-check`, one portion a turn; a portion starts nothing after 13 minutes and
a stopped run carries on, while a failed one is run again from the start. A
second command on the same tree is refused while one is working, and a run
stops if the tree it measures is edited. On a free Mac: the protected files a few minutes, the
whole suite 6 to 12, a record about 11, then six workers on the faults: a few
seconds for most, minutes for one that hangs tests (after three hung tests the
rest are not run). Each result line carries its `seconds`. Each portion counts
against the card's run allowance; on a busy Mac the wait in the queue is far
longer than the run.
Data is in `~/.dark-army/test-quality/` (0700), written only from outside the
box. Exit 1: a protected test failed or the run could not finish; exit 2: the
seal did not hold.

## Test proof runs

`.claude/skills/buildidea/proof.py` (`docs/agents.md`, *Test proof*) is not suite
time: it writes no row in the gate ledger and nothing to the test-time figures,
so it does not count towards the limits above. A card gets at most five planted
mistakes, one harmless change per test that reads source text, ten minutes of
runs and two minutes per interpreted run; past a bound the rest is `NOT PROVEN
time`. A compiled run (Swift, `xcodebuild`) waits its turn in the suite queue
under the label `proof`.

## A test that failed on an overloaded Mac

The merge check (`landing_check.second_chance`, 26 Dec 2026) runs a failed test
again instead of stopping the merge, only when all of this holds: the busiest
minute of that run had `OVERLOAD_PER_CORE` (2) waiting programs per core or
more; at most `RERUN_MOST` (5) tests failed and every one is named; and the
card changed neither the test's file nor a source file the test names. Each is
then run `RERUN_TIMES` (3) times alone, and one red among
them stops the merge as before; an iPhone test starts cold each time. A few
host tests take no turn in the test queue for it, an app's one turn for all
three rounds (27 Dec 2026: a test of 0.8 s had stood in line for each). A Mac that was not overloaded gives no second
chance. *Why three:* on the same day an iPhone test that looked like bad luck
was a real bug, red on 8 of 12 cold starts.
It is never silent: the card gets a note naming the tests, `merge_check_ran`
counts them (`rerun_tests`), and each is a line in
`~/.dark-army/overload-reruns.jsonl`. A test that needs it three times in a
week gets one Prep card of its own (`_lane_note_reruns`).

**What stopped, and how busy it was, is kept** for the flaky list
(`docs/test-budget.md`, *Tests that fail on a busy Mac*): a suite that stops a
merge adds its failed tests to `~/.dark-army/merge-stops.jsonl`, each marked as
the card's own or not and with the card's branch, and a test run's row in `suite-runs.jsonl` carries
`load_most`, the busiest load while it ran.

**A timing test never stops a merge** (27 Dec 2026). `landing_check.TIMING`
(empty since 30 Dec 2026: its four tests were repaired or taken out)
names the tests whose verdict is a stopwatch's, each with what was seen. A red
one is a line in the check's log and a name in the same note on the card, and
the merge goes on, on a calm Mac too. It runs with its suite as before, since a
run of its own would cost another turn. The list holds single tests, at most
`TIMING_MOST` (8), and never one of access, secrets, lost data or a destructive
press (`test_guard_tier.py`); the way off it is a test that waits for what it
needs.

**A review's runs are not the card's.** `suite_lock.py` knows a Review & merge
helper by the `BOB_COMPANION_ORIGIN` its terminal was opened with, writes its
runs down as `review` and counts none of them against the card's 20 runs or 8
phone runs. The stuck rule still stops it.

**A full run stands at the back** (`tools/full_run.py`, the night chore and a
release; `docs/maintenance-runs.md`, *The full test run*). It is
`landing_check.py` with `DARK_ARMY_CHECK_SCOPE=full`: all three suites whole in
`.worktrees/full-run`, nothing asleep, no `--front`, four hours to wait
(`FULL_WAIT_SECONDS`) and 90 minutes to test. Its second try ignores the load
and the card: at most five named failures, run again alone, all green.

## A browser in a box

The "Google Chrome quit unexpectedly" windows of December 2026 were agents'
own: a `sandbox-exec` box that blocks a service Chrome reports to at start
crashes it at once (26 Dec, `tools/fault_box.py`, four windows; 29 Dec, a
hand-made box in an eight-rule loop, fifteen). Proved on Chrome 159.0.8154.113,
macOS 27.2: `com.apple.coreservices.launchservicesd` is necessary; it and 21
more (`boxed_browser.SERVICES`) are sufficient together, the others never
tried one by one. `bootstrap_look_up` asks in 0.04 s and starts nothing.

- **Ask first.** `taste_measure.py` asks for that one service and starts
  nothing where the answer is no. No box is loosened.
- **A box of your own:** `python3 -I host/dark_army_daemon/boxed_browser.py
  run --profile <file> -- <browser> <args>` asks for all 22 and starts once. A
  crash at start is written down; no further start until the note's id is
  passed back once with `--after`.
- **Guards:** the installed hook refuses such a typed command; the pack's
  `gate.sh chrome` names a file that does it (`CHROME BOX:`).
- **Hiding the window does not work** for Chrome: a crash handler set by the
  starter is inherited, but Chrome's `restrict` flag keeps it from receiving,
  and library insertion is blocked by the same flag.
- **Left to the person**, none switched on: accept one window for a new cause
  (chosen); turn crash windows off for the whole Mac (`DialogType`, which hides
  your own Chrome's too); a separate test browser (a download, unproved).

## The phone's simulator tests

**The rule.** `xcodebuild test` on `BobPhone` boots an iPhone simulator and
builds the whole phone app, the heaviest job an agent starts on this Mac: six
runs in about three hours on 7 Dec 2026. It runs locally only when the change
touches `ios/`, decided by `bash .claude/skills/buildidea/gate.sh phone`
(`PHONE: run`, exit 0, or `PHONE: skip`, exit 1). Any other change leaves it to CI's `Phone (xcodebuild test)` job,
which `tests.yml`'s `changes` job runs for every push touching `ios/` and is
unchanged.

**On one phone, in order** (27 Dec 2026). Neither test bundle is `parallelizable`
in the scheme, the one place every run shares, so no command says how many
phones it wants. For a day Xcode made copies of the iPhone and gave each test
class to one: 1,530 tests in 351 s on five copies instead of 785, and 413 to
594 s on three. Every copy is a whole started iPhone of about 180 programs:
three of them and the named one were 725 programs at load 420 on 18 cores, and
the tests that failed by chance failed then. `gate.sh reuse phone` still counts
the lines a run on copies prints.

**Why `^ios/` alone.** Everything the phone shares lives inside `ios/`:
`BobPhone.xcodeproj/project.pbxproj` references no source outside it (the only
`../` hits are `@executable_path` run paths), the byte-identical cross-client
copies sit under `ios/` and are pinned by always-on host tests, and the
generated inputs are written under `ios/` by their tools.
`test_phone_local_rule.py` pins that. CI's filter also names
`.github/workflows/(tests|phone-tests).yml`; those files are proved by running
them in CI, which a local simulator run cannot do, so the local rule leaves
them out. CI's rule is a superset and fails toward running.

**Once per code, in the queue** (22 Dec 2026). `gate.sh run phone` takes the
suite lock (exit 75 is no attempt) and stamps its log with the fingerprint of
the other suites plus `xcodebuild -version`, `xcode-select -p` and the
simulator runtimes. The checker asks `gate.sh reuse phone`: the same bytes and
tracked files anywhere in the tree (a commit of exactly those files still
counts), the same tools, the canonical command from the
checkout's root (only the iPhone's name is free, so `-only-testing` is refused)
and a green summary in every bundle (`gate.sh run phone` refuses any other
destination, an `id=` one included, before building); anything else, or a tool that cannot be
read, is `RERUN`. While `ios/` is unchanged since a green run, `gate.sh phone`
answers `PHONE: later` (exit 1): permission to wait, never proof. The finished
code is settled by the final run (`gate.sh phone --final`, which never answers
`later`; `references/implement.md`, *Phase 6.10*). Outside `gate.sh`, run it as
the command below, which starts the phone inside both locks; so does the merge
check. A run that freezes is ended and repeated as *Two test runs at most* says.

**What stays on.** The `swiftc`-based phone checks are not gated further:
`host/tests/swift_build.py` keys every build on every input byte and caches
green builds, so with `ios/` untouched `test_every_phone_source_parses` took
0.09 s and `test_phone_card_hold.py` 14 tests in 0.26 s. They are the always-on
floor the `host` job and the verifier rely on.

**Just a few test classes.** Inside a `/buildidea` run, `gate.sh run
phone-targeted <dispatch> [--on <iPhone>] -- <Class | Class/testName |
Target/Class>…` writes the long command itself: the class names are looked up in
the test targets (a wrong one is answered with the closest, exit 2), the iPhone
is `simulator-pick`'s, and it queues like `run phone`. Its green runs spend no
attempt and it never satisfies `reuse phone`.

**Which iPhone.** Full phone tests use the **iPhone Air**. `gate.sh
simulator-pick` names it when the newest plain iOS has one that has not kept
crashing lately, whether it is off (the helper starts it) or busy (the run
waits its turn); otherwise it names another and says why on stderr. Another
iPhone is for a plan that names one, or for a frozen run's one repeat.

**The command.** `python3 tools/suite_lock.py --label phone -- bash
.claude/skills/buildidea/gate.sh simulator -- sh -c 'cd ios && xcodebuild test
-project BobPhone.xcodeproj -scheme BobPhone -destination "platform=iOS
Simulator,name=<iPhone>" -skipPackagePluginValidation -derivedDataPath
"$SCRATCH/build/phone"'`, where the name is what `gate.sh simulator-pick`
prints (`gate.sh run phone` queues and boots by itself).

**What needs no approval** (the person's word, 23 Dec 2026):

- the queue command above, `gate.sh run phone`, `gate.sh simulator --` and
  `gate.sh simulator-own` (*A phone of your own*, below);
- the look pictures: `python3 tools/suite_lock.py -- python3
  tools/phone_look_pictures.py --device '<iPhone>' --derived-data <dir>
  --drawings <dir> --out <dir>`.

**What is refused.** A direct `xcodebuild test` or `test-without-building`, by
`tools/phone_test_guard.py`, a `PreToolUse` hook in this project's
`.claude/settings.json` whose refusal names the queue; and `xcrun simctl
shutdown` and `xcrun simctl create`, by deny rows. The pictures tool
runs on a phone of its own that `gate.sh simulator-own` makes and removes.

**Why a hook and not deny rows.** Auto mode read the two `xcodebuild` rows as a
ban on the tests themselves and refused 3 of 38 queue calls on the afternoon of
23 Dec (0 of 223 before the rows).

The hook is a pointer, not a security boundary: any failure is an allow, and a
command spelled another way gets through. Codex and Grok read neither it nor
the deny rows. A new session, and a card folder cut after this landed, has the
hook at once; an older card folder keeps its own copy of the settings until
main is merged into it.

**Why the helper boots** (22 Dec 2026). `xcodebuild test` shuts down a
simulator it booted itself, so every run that finds it off is another cold
start, and the iOS 27.2 simulator's SpringBoard sometimes aborts in its first
wallpaper snapshot, 9 to 15 s after it started, before the tests or during
them; macOS puts "SpringBoard quit unexpectedly" in front of the person. The
crash is Apple's and no frame is ours. Four crashes that day, one day's
evidence, so a strong hint and not a proof:

| Group | Crashes / boots |
|---|---|
| iPhone 18 Pro | 4 / 43 |
| every other simulator | 0 / 59 |
| rebooted within 60 s of its last boot | 3 / 12 |
| every other boot | 1 / 90 |
| another simulator booting within 60 s | 0 / 6 |
| no other simulator booting within 60 s | 4 / 96 |

**Booted once, settled, left on.** Inside the device's lock, `gate.sh
simulator-boot` starts a phone that is off (`bootstatus -b`), then waits until
`com.apple.SpringBoard` has kept one process for 20 s, at most 90 s, the
start and that wait together within 150 s (under the line's 300 s idle limit
after a 120 s wait for the phone); a phone
already on costs one look at the device list. A failure is one line and the run
goes ahead. The helper never shuts a healthy simulator down, and nobody else
should; it switches off only a phone that keeps crashing, and removes only one
it made (below). `gate.sh simulator-pick` names the iPhone Air (*Which iPhone*),
else a phone that is on and free, else one that is on, else any; the test
line's repeat asks it for another one that is already on.

**A home screen crash is not an attempt.** Only `gate.sh run` judges crashes,
from the moment the run got its phone (`simulator-since:` in its log). A red
run whose phone left a new SpringBoard report, and no report of ours or of the test runner from that
phone, prints `SIMULATOR CRASHED` and exits 75 with no ledger row, once per
gate and dispatch; the second time it counts. A report that cannot be read
counts as ours, a green run is never touched, and a run the test line ended
(exit 76) is answered as that. After any such gate, `CRASH REPORT:` lines name what
crashed while it ran; they change no exit code.

The `gate.sh simulator --` form judges no single crash and prints neither line
(a phone that keeps crashing it does end, below): on a
red run there with a new `SpringBoard-*.ips` for that iPhone, run it once more.

### A phone that keeps crashing

23 Dec 2026: one simulator crashed 28 times in 17 minutes (`PosterBoard`
reading back its own saved wallpapers), a Mac message each time. The crash is
Apple's; the helper stops the flood.

**The rule.** Two crash reports of the same Apple app (`procPath` holds
`.app/`) from one device within 60 s. Our own app and the test runner never
count, nor does a service outside an app, nor `SIGTERM_TIMEOUT` (a service
slow to stop at a switch-off).

**When.** While the command runs, and once at its end. `simulator-boot` keeps
the command as its child and sleeps in one `kqueue` wait on the report folder
and the command's exit; if the watch fails it only waits. A loop during the
wait for the home screen means the command never starts.

**What happens.** The command and what descends from it are ended (SIGTERM,
SIGKILL 10 s later). The phone is switched off only if this run holds its lock
and nobody holds its other key (name or id), or the run made it; otherwise it
is only named. `simulator-looped-<udid>` in the lock folder makes
`simulator-pick` leave it out for 12 hours, for every run. The run prints
`SIMULATOR LOOPING: …` and exits 75. A loop seen only after a green end
switches the phone off and leaves the run green. When our own app or test
runner also crashed on that phone during the run, it prints
`SIMULATOR LOOP, COUNTED: …` instead and a run that was not green exits 70.
The merge check asks `simulator-pick` too.

**Not an attempt, once.** Under `gate.sh run` such a run shares the home
screen's one free repeat per gate and dispatch (`SIMULATOR CRASHED`); the next
is counted, as exit 70. A crash of our own always counts. Run it again on the
phone `simulator-pick` names. A phone no run is using is not watched, and
crashes minutes apart are not seen as a loop.

### A phone of your own

`bash .claude/skills/buildidea/gate.sh simulator-own [--like <iPhone>] --
<command>` (no `SCRATCH`) makes a phone of that model (default `iPhone 17`),
boots, settles and watches it, gives the command its id in
`DARK_ARMY_SIMULATOR_OWN`, and deletes it at the end (10 s after a normal end,
at once when told to stop). Never `simctl create` one by hand: this project's
`.claude/settings.json` refuses it.

The phone is named `own-<card folder>-<8 hex>`, never `iPhone …`, so
`simulator-pick` cannot offer it. Before the phone exists a record
`simulator-own-<name>.json` is written in the lock folder and `flock`ed for as
long as its maker lives. A cut-off run leaves a free record; the next
`simulator-own`, or `gate.sh baseline --remove` (which `close-out.sh` runs),
in the same checkout deletes that phone. An unrecorded phone, another
checkout's record and a live maker's are left alone.

**The day's figure.** `python3 tools/crash_tally.py --day 2026-12-22` counts
that day's reports by cause, ours or Apple's, and the simulator boots. Names
and counts only.

Before the orchestrator writes `ship-delta-paths.txt`, `gate.sh phone` reads
the tree against the Phase 0 snapshot; an `ios/` file already dirty before the
run with an unchanged status line reads as the person's and answers skip, which
CI's phone job still covers.

## One simulator at a time

Two test runs driving one iPhone simulator kill each other. Both gate helpers
(Dark Army's and the agent pack's) carry one byte-identical block, pinned by
`test_simulator_lock.py`, that makes such runs take turns.

**Which runs.** A command whose words name a `platform=<OS> Simulator`
destination. The **device key** is that text: its `id=`, else its `name=`,
else `unnamed`. Runs on different keys never wait for each other. The lock is
a `flock` taken by macOS's own `/usr/bin/lockf`, so a killed holder frees the
device at once, on `simulator-<key>.lock` in `~/.dark-army`
(`DARK_ARMY_SIMULATOR_LOCK_DIR` overrides it). A waiting run prints
`simulator lock: waiting for another run on <device>`.

**How to get it.** `gate.sh run` does it itself; a command run by hand or by a
verifier goes through `gate.sh simulator -- <command>`, a plain pass-through
when no simulator is named, needing no `SCRATCH`.

**The order: the test line first, then the iPhone.** In Dark Army's checkout
the command is `suite_lock.py --label phone -- gate.sh simulator -- ...`, so a
run still standing in line holds no iPhone. It also keeps the line's repeat on
another iPhone right: the verb reads the new name and takes that lock.

**The waits.** 1800 s outside the test line; 120 s inside it, because
everybody stands behind a run that has its turn and the line ends one doing
nothing for 300 s. `DARK_ARMY_SIMULATOR_LOCK_TIMEOUT` overrides both. A wait
that runs out exits 75 and nothing ran; under `gate.sh run` it prints
`LOCK TIMEOUT` and is not an attempt.

**Never the reason a run cannot happen.** With no `lockf`, or a lock folder
that cannot be written, the run goes unlocked and says `unavailable`. A run
that already holds a device does not wait on itself. One limit: the same
device named once by `name=` and once by `id=` takes two locks. The
machine-wide suite lock (*Two test runs at most*) is unchanged.

## A run's own temporary folder

Every run started through the queue, and every pytest run started by hand, gets
a short folder of its own, `/tmp/da-run-*`, as `TMPDIR`, and removes it when it
ends (`tools/run_tmp.py`, 25 Dec 2026). The shared folder held 129,087 entries
on 24 Dec, one listing of it took up to 393 ms, and many tests list a parent of
their own folder again and again.

- **One per outermost run.** `suite_lock.py` makes it once its turn is taken and
  removes it after giving the turn up, so the next run does not wait for the
  clearing; a repeat on another iPhone reuses it. `host/tests/conftest.py` does
  the same for a pytest run outside the queue. Inside either, a nested run finds
  `DARK_ARMY_RUN_TMPDIR` equal to `TMPDIR` and reuses the folder.
- **Keeping a failed run's files.** `DARK_ARMY_RUN_TMPDIR="$TMPDIR"` in front
  of the command makes no folder, which is also how a run "before" is measured.
- **The caches stay shared and warm**: `DARK_ARMY_SHARED_TMPDIR` names the Mac's
  folder, where `dark-army-tests-pycache` and `dark-army-tests-swift` live. Once a day
  the first host run starts `tools/pycache_prune.py` beside itself, which drops
  the bytecode of folders that no longer exist and keeps the rest warm.
- **So do Swift's lock files.** SwiftPM keeps them in `TMPDIR`, so for a command
  naming `swift`, `xcodebuild` or a `phone_` tool they are linked from the run's
  folder into the shared one. The names are SwiftPM's own, read under Swift
  6.4.4. If a later version renames them, builds still work, but two in one
  build folder stop waiting for each other.
- **A run that is cut off.** A small helper waits on a pipe the run holds (and
  the queued command with it) and removes the folder once every holder is gone.
  Only the folder that was made is removed: not a link, this user's, the same
  device and inode, the prefix. Not covered: the helper killed as well, a power
  loss or a restart; macOS clears `/tmp` of entries unused for three days.
- **Never in the way.** A folder that cannot be made is one line (`run folder:
  ... using the shared one`); a copy of `suite_lock.py` without `run_tmp.py`
  beside it says nothing.
- **Not covered:** a bare `swift build` or `swift test` outside the queue, card
  folders cut before this, and `ibtoold-*` entries of phone builds, which were
  not tried here. The first Swift build in a new checkout still leaves three
  empty lock files in the shared folder.

**Measured 25 Dec 2026**, each pair in one session, "before" with
`DARK_ARMY_RUN_TMPDIR="$TMPDIR"`. Wall is pytest's own last line, user and
system come from `/usr/bin/time -p`. The shared folder held 55,718 entries at
the first run and 57,093 at the first whole suite (129,087 the day before;
macOS had cleared much of it). Other agents' runs shared the Mac throughout
(load 6 to 16), so read one pair, not one figure.

| Folder | Run | Wall s | User s | System s | Entries left behind |
|---|---|---|---|---|---|
| shared folder | `test_merge_lanes.py` (41 passed), before | 121.0 | 19.0 | 69.2 | up to 313 |
| own folder | `test_merge_lanes.py` (41 passed), after | 65.8 | 16.1 | 26.9 | 0 |
| shared folder | whole host suite (26,761 passed), before | 417.9 | 1110.2 | 923.9 | up to 471 |
| own folder | whole host suite (26,761 passed), after | 389.0 | 1048.0 | 849.7 | 0 |

"Left behind" counts new `tmp*`, `TemporaryDirectory.*`, `dark-army-tests-*`,
`bobpty-*` and `bob-panel-tests-*` entries. "Up to" is what appeared in the
shared folder while the run went, other runs' included. The 0 rows come from a
run whose shared folder was an empty stand-in with the two caches pointed at the
real one: nothing but a test cache appeared in it. Clearing the whole suite's
folder took under half a minute, after the turn was given up.
