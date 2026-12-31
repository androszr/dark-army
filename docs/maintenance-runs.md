# Maintenance runs

Scheduled maintenance is a clock for **card-less chores**: every night a
switched-on chore opens one read-only session in Dark Army's own checkout,
the session writes a report in the scout shape, and it may file **one Prep
card a day**. It never starts work, never moves a card past Prep and never
merges or pushes. One chore is a script and no session: *The full test run*,
below. This is the long-form contract; `CLAUDE.md`,
`docs/context-host.md`, `docs/context-board.md` and `docs/kill-switch.md`
point here. Code: `maintenance.py` (pure), `daemon_maintenance.py` (the
verbs), the `maintenance` section in `api_server.py`.

## The standing gesture, and its seven bounds

`CLAUDE.md`: *only a deliberate human gesture puts work in front of the
launcher.* **A schedule the person switched on is a standing gesture for its
chores**, as a goal card's START is for the cards its pilot files
(`docs/context-board.md`, *Goals and autopilot*). It is bounded seven ways,
and every bound is decided by Dark Army, never by the run:

1. The master switch `maintenance_enabled` is **off by default**, not in
   `first_run.FIRST_RUN_PREFERENCES`, and each chore has its own switch
   (`maintenance_docs`, `maintenance_sweep`, on under the master;
   `maintenance_crew`, **off even under the master**, because it spends more
   of the allowance and an upgrade must not start it where maintenance is
   already on: `Chore.default_on`, read by `maintenance.prefs`, the daemon's
   start-up dict and the menu-bar app alike).
2. `board_dispatch_enabled` must be on: the desk switch gates everything and
   the phone cannot turn it on.
3. A run starts only inside the **night window**: `maintenance_hour` to
   `+ WINDOW_HOURS` (4), local time, default 03:00. There is no catch-up later
   in the day. A window opening at 23 spans midnight and belongs to the day it
   opened (`window_day`).
4. Each chore runs **at most once per window day**. The day is written to the
   ledger **before** the spawn, so neither a restart nor the kill switch can
   fire it twice. A crash between the write and the spawn costs that night's
   run and never causes a second one.
5. The five-hour window must be under `goals.BUDGET_SHARES["light"]` (25%).
   `goals.budget_hold` decides: a reset instant already past reads as 0%, and
   an unknown reading holds, with words. The scheduler remembers the last
   reading (`_maintenance_reading`) because at 03:00 there may be no live
   Claude row; a daemon restarted overnight with nothing running waits until
   one exists. This fails closed on purpose.
6. A chore does not start while its previous run's terminal is still open
   (the person closes it). One open terminal per chore, at most.
7. The run files **at most one card per chore per day, in Prep only, never
   with a plan and never a goal**. Enforced in `_handle_board_card_request`
   (`_maintenance_card_rung`), before the plan route, not in the prompt. The same
   stamp is refused on `attach_plan_by_session`, which would otherwise move
   the Prep card to Backlog, and `dark_army_attach_plan` and every other
   channel verb but `add_card` are denied in the run's argv.

**What it does not change.** *The daemon acts on a session in exactly eight
places* (`docs/session-state-contract.md`) is untouched: the scheduler starts
a session, types into none, closes none and answers no prompt. A run that
meets a permission prompt waits in Needs you; autopilot's rule holds, Dark
Army never answers it.

## Why the daemon is the clock

It already holds the five-hour reading, `board_dispatch`, `_dispatch_lock`,
`_launch_inflight` and the pty broker; a launchd or CLI-scheduled run would
bypass all five and appear as a session Dark Army did not stamp. The kill
switch takes the daemon down, so the clock dies with everything else and needs
no stop path of its own.

## The ledger

`paths.MAINTENANCE_PATH` (`maintenance.json`, 0600, in `paths._PRIVATE_FILES`:
it holds pty handles). `{"version": 1, "runs": [{id, chore, day, started_at,
handle, state, line}], "cards": {chore: day}}`, the newest `MAX_RUNS` (30)
runs. Forward-compatible: unknown keys kept, missing keys defaulted, a corrupt
file reads as no runs (which could allow one extra run that night, bounded by
the window, the share and the open-terminal rung). Written on the executor.

A transient start refusal (`dispatch.is_transient`) removes the day mark so
the next tick retries inside the window; a lasting one keeps it and stores the
refusal's words as the run's `line`.

## The guard and the lock

`start_maintenance` runs under `_dispatch_lock`, **re-runs `due` at the moment
of the start**, and then follows `open_mission`'s sequence: own checkout
(`_find_own_checkout`), enrolled, `dispatch.adhoc_guard` (with
`_maintenance_attempt` for `DISPATCH_COOLDOWN`), `dispatch.resolve_executable`,
`dispatch.mission_argv` with `card_prepare.agents_json`, then
`dispatch.spawn_local` stamped `origin.stamp("maintenance", run_id, chore_id)`.
The launch is recorded in `_adhoc_launches`, which `_launch_inflight` already
sweeps, so the one-per-project bound holds against `dispatch.guard` in both
directions and no new leak-able map exists. A chore holds **no parallel
slot** (`board_queue.claims` counts cards); it is read-only, so sharing a tree
with a card run is harmless. At most one chore starts per tick.

## The scheduler

`_maintenance_scheduler` wakes every `TICK_SECONDS` (60) and reads the wall
clock fresh, so a Mac asleep overnight only shortens the window. Per tick, on
the loop, it does dict reads only. It is created in `run()` beside
`_scratch_task`, never by a bare `BobDaemon()`, and does nothing while the
master switch is off. A raise is logged and the next tick still comes.
`_maintenance_notify` calls `_notify_board` only when `maintenance.drift_key`
changes, so the section is news when a line changes and never on the clock;
the menu-bar setters ask for it over the loop (`call_soon_threadsafe`).

## The three session chores

All are `maintenance.SESSION_CHORES`, with their own brief, constant opening prompt
and `--allowed-tools` narrowing: the checkout's `Read(//<root>/**)`, `Grep`,
`Glob`, the exact commands the brief runs, `Edit(//<root>/scout/**)` and the
one card verb. **Never a bare `Read`, `Bash(*)` or a write outside `scout/`.**

- **`docs`** (Docs check): `tools/ship_efficiency.py inventory --check`,
  `tests/test_docs_current.py` and `tests/test_claude_md_size.py`, and the
  paths and symbols the root and subject documents cite, against the tree.
- **`sweep`** (Leftover folders): `git worktree list --porcelain`, the
  `.worktrees/` folders and their sizes (`du -sk .worktrees/*`) and
  `git branch --merged`. It deletes nothing: DELETE stays the person's press
  (`docs/card-worktrees.md`), and scratch stays with the automatic sweeper
  (`scratch_sweep.py`).

- **`crew`** (Crew check): grades yesterday's finished card runs and proposes
  the brief fix (*The crew check*, below). It runs no command but the report
  checker and `date`.

Each writes `scout/<YYYY-MM-DD>-maintenance-<id>/report.md` in the scout
shape (`- **Card:** none — scheduled maintenance`), checked by
`.claude/skills/scout/scout_check.py`; `scout_index` lists it in the Mac's
Reports tab and the phone's Scouting tile with no new reader. The run ends
with `## Work done` and no `bob-tldr`, so it lands in Idle, not Needs you, and
its terminal stays open until the person closes it (rung 6).

**The rule spellings were measured** on CLI 2.1.332 with `claude -p` (12 Dec
2026), an unlisted command asked beside each, and **under the project's real
`.claude/settings.json` allow list** (loaded with `--settings`, because `-p`
ignores a project's allow entries for an untrusted folder):

- `--allowed-tools` only **adds** to that allow list, which pre-approves
  `git add:*`, `git commit:*`, `.venv/bin/pytest:*`,
  `cd host && .venv/bin/pytest:*`, the `suite_lock.py` wrappers and, wholesale,
  every `mcp__dark-army` / `mcp__bob` verb. Measured with only the run's own
  allows: `git add -A`, `git commit`, `cd host && .venv/bin/pytest
  ../scout/x/test_x.py` (a test file the run itself wrote under `scout/`) all
  ran unprompted. A maintenance run is therefore **not** read-only unless it
  also carries `--disallowed-tools`.
- A **deny outranks an allow**: with the same allows plus the deny list
  (`maintenance.disallowed_tools`), `git add`, `git commit`, both wildcard
  pytest spellings and `suite_lock.py` were all denied, and an exact allow of
  `cd host && .venv/bin/pytest …` was denied too. So the docs chore runs
  `host/.venv/bin/pytest -q -p no:cacheprovider -c host/pytest.ini --rootdir
  host host/tests/test_docs_current.py host/tests/test_claude_md_size.py` from
  the root: it starts with `host/`, matches neither project wildcard, is
  allowed as the exact string, and ran; the same binary on `scout/x/test_x.py`
  was denied.
- **Nothing from the project's Bash allow list is kept.** `ship_efficiency.py
  inventory:*` takes `--output <path>` (JSON written anywhere) and argparse
  accepts any unique abbreviation: `--o`, `--outp`, `--o=path` all write (a
  reviewer wrote a file with `--outp`), and `--root` / `--baseline` read any
  path. A deny on the long spelling cannot close that, so the wildcard is
  denied with the rest and the run allows only the exact string
  `python3 ./tools/ship_efficiency.py inventory --root . --check`. The leading
  `./` is what makes the project rule miss it. Measured under the project
  allow list with every project Bash rule denied: that exact string ran;
  `--outp scout/x/o1.json`, `--o=scout/x/o2.json`, `--root /tmp`,
  `--baseline /etc/hosts` and the same command without the `./` were all
  denied, and no file was written. `scout_check.py` is spelled the same way
  (`python3 ./.claude/skills/scout/scout_check.py <path>` ran; the spelling
  without `./` was denied). It takes any path, so the allow ends in `*`, which
  is harmless: it opens its argument read-only (`O_RDONLY | O_NOFOLLOW`),
  writes nothing and executes nothing.
- **A trailing `*` does not cover a shell redirect or a chained command.**
  Measured (12 Dec 2026, same method): with `Bash(python3
  ./.claude/skills/scout/scout_check.py *)` and `Bash(du -sk .worktrees/*)`
  allowed, `… scout/x/report.md > probe1.txt`, `du -sk .worktrees/a > probe2.txt`,
  both `>>` forms, `…; touch probe5.txt`, `… && touch probe6.txt` and `… | tee
  probe7.txt` were all denied and no probe file was written; the bare
  `scout_check.py scout/x/report.md` and `du -sk .worktrees/a` ran. No extra
  deny rule was needed. `test_maintenance.py` checks that every command a brief
  names is allowed and matched by no deny rule.
- The deny list is built at spawn: the static doors, every project
  `Bash(...)` allow rule, and every channel verb but
  `add_card` under both registrations. Measured with a stand-in MCP server
  named `dark-army`: with `mcp__dark-army` allowed wholesale and
  `--disallowed-tools mcp__dark-army__dark_army_attach_plan`, that tool is
  **removed from the session** while `add_card` still ran. `--setting-sources
  user` is not used: it would drop the project's key-protecting deny rules.
  The test in `test_maintenance.py` checks the deny list against the real
  project allow list, so a new project rule that could run code fails it.
- `Edit(//<root>/scout/**)` allows the write tool inside `scout/` and denies
  it outside (`Write(...)` alone allowed neither).

A rule that stops matching turns every night into a stuck prompt, so
re-measure after a CLI major version.

## The full test run

The fourth chore, `full_tests` (*Full test run*, `script=True`), runs every
test on the main line once a night. It opens **no session**: the daemon starts
`tools/full_run.py run --why night` with the checkout's `host/.venv` Python,
in its own process group, output in `~/.dark-army/full-run.log`. Its switch is
`maintenance_full_tests`, **off even under the master switch**. It takes
bounds 1 to 4 (master and chore switch, board dispatch, the night window, the
day written before the start) and not 5: it uses no Claude usage. Bound 6 is
the running process; the script's own lock refuses a second run across a
restart. The kill switch ends a run while the app is alive (it sweeps the app's
children, `dark_army_menubar/kill_switch.py`, `plan`); a run outlives only an
ordinary Quit. A start newer than the newest row, with no process behind it,
reads *started …, left no result*.

**The script** checks main's tip out in `.worktrees/full-run`, runs that
commit's `tools/landing_check.py` there in its `full` scope and removes the
folder. A tip already green on an undamaged record is not run (the row is
marked `seen_at`); a run that ends early still writes a `not_proved` row. The
`full` scope
(`DARK_ARMY_CHECK_SCOPE=full`) runs all three suites whole: nothing asleep or
carried, no test budget, at the back of the test queue. A few named failures
(at most `RERUN_MOST`) are run again alone, whatever the load, and pass only
when all pass; one that needed it twice in a week (`FULL_CARD_AT`) is `flaky`.
The `TIMING` tests count like any other. The host suite also runs the two relay
doors' `node --test` suites (`relay/`, `relay-ws/`, the latter with the main
checkout's `node_modules`, no network); without `node` or the modules the host
suite is `not_proved`, as is a suite where nothing ran (no venv, no iPhone).

**The record** is `~/.dark-army/full-runs.jsonl` (0600, one JSON row a run,
the newest 200): `at`, `why` (`night` / `release`), `commit`, `status`
(`green` / `red` / `not_proved`), `suites` with seconds and failed names,
`red`, `flaky`, `last_green`, `merges_since_green`, `since` (merge titles) and
`minutes`. A wait that ran out, a stuck run or a check that crashed is
`not_proved`, never red.

**What the daemon does with it** (`_full_run_refresh`, every tick, switch on
or off): the chore's line is the newest whole run (*Last full run … — passed*),
each new row is counted once (`full_run_ended`), and a red or flaky night
files **one Prep card**, `Full test run failed` (`Tests that fail by chance`
when nothing was red), naming the tests and the
merges since the last green run, cut to the board's prompt limit (*and N
more*). No card while an open one of either title holds every name this one would
write. A card the board refuses is logged and the row is passed.

**After a green night run** the script runs `tools/flaky_list.py prove` as its
child, output in the same log; its result never changes the run's verdict
(`docs/test-budget.md`, *Tests that fail on a busy Mac*). The daemon reads the
record each tick (`_flaky_refresh`): the chore's line says how many tests are on
the list, a proof that ended is counted once (`flaky_tests_listed`), a new real
fault files a Prep card, and the newly proven file at most one a week, one open
at a time, as many as the card's prompt holds whole.

**A release asks it** (`full_run.py green --commit <sha>`, the releasing
skill). Suite by suite: the newest completed GitHub Tests verdict for it on
that commit is a success, or the
newest verdict on the record from an ancestor commit since which nothing the
suite tests has changed is green (`full_run.TESTS`: for the host any file, for
the panel `panel/`, `ios/` and shared fixtures, for the iPhone `ios/` and
shared fixtures). A missing or damaged record proves nothing.

## The crew check

The third chore reads Dark Army's own crew at work and writes the morning
report that names which brief, skill or `CLAUDE.md` line made yesterday's
runs waste effort. It is `maintenance.CHORES`' `crew`, with
`prepares_input=True`, and its code is `crew_check.py` (pure) with
`_crew_prepare` in `daemon_maintenance.py`.

**The input.** `start_maintenance` calls `_maintenance_prepare` after
`resolve_executable` and **before** the day mark. `_crew_prepare` reads
`BoardStore.finished_runs_between` for the 24 hours ending when tonight's
window opened (`crew_check.window`), then does everything that blocks in one
executor hop, `crew_check.prepare_folder`. The read joins `cards.project`,
the enrolled label, never `card_runs.root`: a card run's root is often its
worktree and a root filter silently misses those runs. An open run, a run
with no session and another project's run are never read. A run whose
transcript `_claude_transcript` cannot find (Codex, Grok, pruned) is dropped
before sampling and counted in `available` only. At most `MAX_SAMPLED` (8)
runs are kept, the ones with the smallest `sha256(card_id + day)`:
deterministic, and not biased to the newest.

**Condensing and privacy.** Each run becomes `runs/<n>.md` under
`scout/<day>-maintenance-crew/` (folder 0700, files 0600, `scout/` git-ignored)
beside `input.json`. A file holds what the person asked, each tool the run
used with its `is_error` flag and failure class, the skills and briefs loaded
(with their digests, `skill_costs.file_version` for a brief), the prose
volume, the final message and Dark Army's own figures. **No tool output text
is ever kept**, only class and flag, and a `user` row the harness wrote (a `!`
command's output, a background task's result, a compaction summary) is not
taken for the person's words; a non-shell tool's input shrinks to its
path-like keys; every string passes `issue_report.redact` (secrets, the home
folder) whole, before any clip; a file with a NUL byte is refused; a read stops at
`MAX_TRANSCRIPT_BYTES` (32 MiB) and says so. Every file stays under
`RUN_FILE_LINES` (500) lines, because the shunt guard refuses a whole-file
read over 1200 lines inside the run and the run cannot use the shunt skill.
The raw session record is never handed over and nothing from a transcript
reaches analytics or the ledger.

**Two figures are not recomputed.** The failed-call count and its top class
come from the run-health ledger's frozen reading (`failed_calls`,
`failed_kind`); the procedure result from the `card_runs` `procedure` column
(`procedure_check.py`). The per-call trail is evidence for the grader, never a
second total, and the report prints no failed-call total computed from it. A
missing figure reads `not recorded`, never 0. `crew_check.procedure_score`
maps the procedure result to a band (all kept 1, one missed 0.8, two 0.4,
more 0.2) and **overrides** whatever the model wrote for `procedure`.

**The scorecards** are `.claude/rubrics/{efficiency,procedure,tests,verbosity}.md`:
four bands (1, 0.8, 0.4, 0.2), each one observable behaviour, and the rule
line *A mistake a skill, brief line or check would have prevented still
counts: name that file.* "Pass" is 0.8 or 1.

**The run** (`CREW_BRIEF`) scores each run, writes `report.md` (opening with
the input's `approval.line`, then the before/after lines, then a per-run
table, then the failures grouped by the file to blame with one proposed diff
under `proposed/` each, **never applied**), writes `grades.json` and files at
most one `Crew:` card for the top group, skipping a fix already in the input's
`open_crew_titles`. It holds no `loop.py dedup` allow: that needs a `*` the
wildcard test forbids, so the daemon hands the open `Crew:` titles in the input
instead, and the one-card-a-day rung bounds the cost of a miss. A night with no
finished runs opens no session and spends no allowance: the day is still
written, as a lasting line (`NO_RUNS_LINE`), or every tick in the window would
re-read the board.

**Grades ingestion and the ledger.** At preparation Dark Army records the
night's own `{nonce, runs: [{card_id, at, procedure_score, loaded}]}` in the
ledger (`nights`, newest 30). The next night's preparation folds the earlier
`grades.json` files in (`crew_check.ingest`) only where the file's `nonce`
equals **that record's**; the folder's `input.json` is the run's to read and
rewrite, so it is never an authority. `loaded` is cleaned to `{kind, name,
version}` (kind `skill` or `brief`, a plain name, a hex digest) and nothing
else. A `grades.json` of an unexpected shape is counted as dropped, and a
folder that fails to parse is marked ingested, so the next night moves on.
`validate_grades` keeps card ids the night listed, scores in the four bands, Dark Army's own `procedure`
score, and blame paths that are relative, free of `..`, exist and start with
`.claude/`, `docs/`, `CLAUDE.md` or `AGENTS.md`. No reason text is stored.
`paths.CREW_GRADES_PATH` (`crew-grades.json`, 0600, `_PRIVATE_FILES`):
`{version: 1, grades: {card_id: {day, at, scores, loaded, blame}}, filed:
[{card_id, day, group, state, settled_at, merged_at}], ingested: [day]}`,
newest `LEDGER_MAX` (500) within `LEDGER_DAYS` (90), forward-compatible like
the maintenance ledger. A card the run files is entered `open` by
`_maintenance_card_commit` and settles to `merged` (its `merge_state`) or
`gone` (the board no longer has it), sticky; `merged_at` is the card's
`updated_at`, which the merge stamps, never the earlier `done_at`. `approval` and `before_after`
turn that into the report's opening figures: Crew cards merged against
deleted, and for each card merged in the last two weeks the efficiency pass
rate of runs that loaded the edited file in the week before and the week after
(a side with no runs is `None`, never 0%). Three analytics events:
`crew_check_prepared`, `crew_grades_recorded`, `crew_card_settled`.

**What the suite cannot see.** The chore's permission spellings against the
installed CLI, and a real night's run: re-measure after a CLI major version.

## The card rung

A card request from a session whose stored origin parses as `maintenance` is
refused when it carries a `plan` or `kind=goal`
(`MAINTENANCE_PREP_ONLY_REFUSAL`), when its chore is not one Dark Army knows,
and when `maintenance.card_allowed` says the chore already filed today
(`MAINTENANCE_CARD_CAP_REFUSAL`). The day's card is **reserved synchronously**
just before `create_card` (no await between check and mark, so two concurrent
requests cannot both pass) and given back when the create fails. A **forged
stamp only restricts the forger** (`origin.py`): nothing here grants anything
to a stamp. Any other session is untouched.

## The wire

- Section `maintenance` (in `_OMITTABLE_SECTIONS`, composed by
  `maintenance.snapshot`): `{available, enabled, hour, window_hours, chores:
  [{id, title, enabled, line}]}`. `line` is prose with absolute clock times
  only (no "in 3 hours", no "ago"); **no handle, path or run id** rides it.
  Both clients draw `line` verbatim.
- The Night maintenance group on Settings ▸ This Mac shows Dark Army's own checkout's
  hard-rules line under the chores, with *See the rules*
  (`docs/goal-readiness.md`); it warns and never gates the chores.
- Markers in `_pipeline_writable()`: `maintenance_supported`,
  `maintenance_writable`; an older Mac sends neither, which decodes false and
  leaves the phone's page saying the Mac does not have it yet.
- Actions `set_maintenance` (`enabled`: `on` or `off`) and
  `set_maintenance_chore` (`chore`, `enabled`), on `LAN_ACTIONS` **and**
  `REMOTE_ACTIONS`, handed through `request_preference` to the menu-bar app
  (`PHONE_PREFERENCES`, `PREFERENCE_REQUESTS`). **The start hour stays at the
  desk**: `set_maintenance_hour` is a `PANEL_ACTIONS` verb only. The phone's
  chore ids include `full_tests`: it is off by default, needs the master switch
  and board dispatch, starts once a window day in the desk's window, runs a
  constant argv with no text from the wire, and the phone can already switch
  chores that start paid sessions.
- Panel: `MaintenanceModels.swift`, the This Mac page's Night maintenance group
  (`SettingsMenuModel.maintenanceRows`). Phone: `MaintenanceView.swift`, Your
  Mac's Night maintenance page, a press held as `settlingPreferences` until a
  snapshot reports it.

## What is not here

The dependency audit (it plugs into `CHORES`; the weekly retrospective landed
as a scout card, `tools/retro.py`, not as a chore), chores in other projects (the agent pack would carry the brief),
chores that edit, a run closing its own terminal (`close-out.sh --close` means
the person asked in words), and anything that deletes. The v1 chores run in
Dark Army's own checkout only. The docs chore's failure count is not a
standing loop's number yet: its report holds prose, not a count
(`docs/standing-loops.md`).

## Not seen by the suite

The real assistant in a real hosted terminal against the installed CLI's
permission rules, and a paired phone over the real door. The manual checks in
the plan cover both: a real scheduled run appears as an ordinary session and
leaves a report; the phone's switch reaches the Mac.
